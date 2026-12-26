export const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';

export type Job = {
  id: string;
  status: string;
  progress: number;
  stage: string;
  message: string;
  filename?: string;
  file_size?: number;
  duration?: number;
  sample_rate?: number;
  channels?: number;
  error?: string | null;
  analysis?: any;
  analysis_ready?: boolean;
  stems?: string[];
  render?: any;
  original_path?: string;
  [key: string]: any;
};

export async function uploadAudio(file: File): Promise<Job> {
  const fd = new FormData();
  fd.append('file', file);
  const res = await fetch(`${API_BASE}/api/jobs/upload`, { method: 'POST', body: fd });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function startAnalysis(jobId: string): Promise<any> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/analyze`, { method: 'POST' });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function getJob(jobId: string): Promise<Job> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}`, { cache: 'no-store' });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function getAnalysis(jobId: string): Promise<any> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/analysis`, { cache: 'no-store' });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function startRender(jobId: string, format: '16:9' | '9:16', fps: number): Promise<any> {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/render`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ format, fps }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export function audioUrl(jobId: string, kind: 'original' | 'stem', name?: string) {
  if (kind === 'original') return `${API_BASE}/api/jobs/${jobId}/audio/original`;
  return `${API_BASE}/api/jobs/${jobId}/audio/stem?name=${encodeURIComponent(name || '')}`;
}

export function frameUrl(jobId: string, t: number, format: '16:9' | '9:16', scene?: string, width?: number) {
  const p = new URL(`${API_BASE}/api/jobs/${jobId}/frame`);
  p.searchParams.set('t', String(t));
  p.searchParams.set('format', format);
  if (scene) p.searchParams.set('scene', scene);
  if (width) p.searchParams.set('width', String(width));
  return p.toString();
}

export function downloadUrl(jobId: string) {
  return `${API_BASE}/api/jobs/${jobId}/download`;
}

export function wsUrl(jobId: string) {
  const base = API_BASE.replace(/^http/, 'ws');
  return `${base}/ws/jobs/${jobId}`;
}
