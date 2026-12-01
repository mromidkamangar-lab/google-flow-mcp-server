import { randomUUID } from "node:crypto";
import { runWithWorker } from "./chrome.js";

export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";

export interface SceneParams {
  prompt: string;
  type: "video" | "image";
  max_credits: number;
  duration?: number;
  resolution?: "360p" | "720p";
  model?: string;
  aspect_ratio?: "16:9" | "9:16" | "1:1" | "4:3" | "3:4";
  variants?: number;
  thinking_level?: "low" | "medium" | "high";
  mode?: "frames" | "ingredients";
  first_frame?: string;
  first_frame_at?: number;
  last_frame?: string;
  reference_images?: string[];
  chain_from?: string;
  reference_from?: string;
  edit_asset?: string;
  agent_scenes?: string[];
  // The scene number each agent scene is saved as. A retry of scenes 7 and 12 keeps scene-07 and scene-12; without it
  // the numbers run on from file_stem.
  agent_numbers?: number[];
  // Reference images for an agent batch: attached once as ingredients in the agent composer (absolute paths, uploaded
  // once, or "asset:<title>"), with a short name each, plus which of them every scene uses (names, per scene).
  agent_refs?: { image: string; name: string }[];
  agent_scene_refs?: string[][];
  // Flow asset names of agent_refs after upload, so a retry round re-attaches without uploading again.
  agent_ref_assets?: string[];
  continue_from?: string;
  attach?: string[];
  continue_mode?: "exact" | "likeness";
  retries?: number;
  download_quality?: "original" | "upscaled";
  output_dir: string;
  file_stem: string;
  priority?: number;
  project?: string;
}

export interface Job {
  id: string;
  status: JobStatus;
  params: SceneParams;
  files: string[];
  attempts: number;
  credits?: number;
  progress?: string;
  note?: string;
  error?: string;
  // Scene numbers a batch still could not make after all its own retries; flow_retry redoes just these.
  failed_scenes?: number[];
  createdAt: string;
  finishedAt?: string;
}

export type JobRunner = (job: Job) => Promise<string[]>;

// Flow is driven like a careful person would: one generation at a time, with a
// randomised pause between them.
const PAUSE_MIN_MS = Number(process.env.FLOW_MCP_PAUSE_MIN_S ?? 5) * 1000;
const PAUSE_MAX_MS = Number(process.env.FLOW_MCP_PAUSE_MAX_S ?? 15) * 1000;
const MAX_WORKERS = Math.max(1, Number(process.env.FLOW_MCP_WORKERS ?? 2));

export class JobQueue {
  private jobs = new Map<string, Job>();
  private activeWorkers = new Set<string>();
  private lastFinished = 0;
  private lastProjectIdx = 0;
  pausedReason: string | null = null;

  constructor(private runner: JobRunner) {}

  add(params: SceneParams): Job {
    const job: Job = {
      id: randomUUID().slice(0, 8),
      status: "queued",
      params,
      files: [],
      attempts: 0,
      createdAt: new Date().toISOString(),
    };
    this.jobs.set(job.id, job);
    this.dispatch();
    return job;
  }

  get busy(): boolean {
    return this.activeWorkers.size > 0 || this.list().some((j) => j.status === "running");
  }

  get(id: string): Job | undefined {
    return this.jobs.get(id);
  }

  list(): Job[] {
    return [...this.jobs.values()];
  }

  retry(id: string): Job | undefined {
    const job = this.jobs.get(id);
    if (job && (job.status === "failed" || job.status === "cancelled")) {
      job.status = "queued";
      job.error = undefined;
      job.finishedAt = undefined;
      this.dispatch();
    }
    return job;
  }

  cancel(id: string): Job | undefined {
    const job = this.jobs.get(id);
    if (job && (job.status === "queued" || job.status === "running")) {
      job.status = "cancelled";
      job.error = "Cancelled by user";
      job.finishedAt = new Date().toISOString();
    }
    return job;
  }

  private pickNextJob(): Job | undefined {
    const queued = this.list().filter((j) => j.status === "queued");
    if (!queued.length) return undefined;

    // 1. Group by priority (highest first)
    const maxPrio = Math.max(...queued.map((j) => j.params.priority ?? 0));
    const top = queued.filter((j) => (j.params.priority ?? 0) === maxPrio);

    // 2. Round-robin across projects so one project's backlog never starves others
    const projects = Array.from(new Set(top.map((j) => j.params.project || j.params.output_dir)));
    const proj = projects[this.lastProjectIdx % projects.length];
    this.lastProjectIdx = (this.lastProjectIdx + 1) % Math.max(1, projects.length);
    return top.find((j) => (j.params.project || j.params.output_dir) === proj) ?? top[0];
  }

  private dispatch(): void {
    const queuedCount = this.list().filter((j) => j.status === "queued").length;
    for (let i = 0; i < MAX_WORKERS && this.activeWorkers.size < MAX_WORKERS && i < queuedCount + MAX_WORKERS; i++) {
      const wid = `worker-${i}`;
      if (!this.activeWorkers.has(wid)) {
        void this.work(wid);
      }
    }
  }

  private async work(workerId: string): Promise<void> {
    if (this.activeWorkers.has(workerId)) return;
    this.activeWorkers.add(workerId);
    try {
      for (;;) {
        const job = this.pickNextJob();
        if (!job) return;
        if (this.lastFinished && this.activeWorkers.size <= 1) {
          const pause = PAUSE_MIN_MS + Math.random() * (PAUSE_MAX_MS - PAUSE_MIN_MS);
          const remaining = this.lastFinished + pause - Date.now();
          if (remaining > 0) {
            this.pausedReason = `pacing: next generation in ${Math.ceil(remaining / 1000)}s`;
            await new Promise((r) => setTimeout(r, remaining));
            this.pausedReason = null;
          }
        }
        if (job.status !== "queued") continue;
        job.status = "running";
        job.attempts++;
        try {
          const files = await runWithWorker(workerId, () => this.runner(job));
          if ((job.status as JobStatus) === "cancelled") continue;
          job.files = files;
          job.status = "done";
          job.error = undefined;
        } catch (err) {
          if ((job.status as JobStatus) === "cancelled") continue;
          job.error = err instanceof Error ? err.message : String(err);
          const retryable = /agent finished without creating/i.test(job.error);
          job.status = retryable && job.attempts <= (job.params.retries ?? 1) ? "queued" : "failed";
        }
        job.finishedAt = new Date().toISOString();
        this.lastFinished = Date.now();
      }
    } finally {
      this.activeWorkers.delete(workerId);
    }
  }
}
