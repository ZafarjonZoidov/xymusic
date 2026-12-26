'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { uploadAudio, startAnalysis, getJob, getAnalysis, startRender, audioUrl, downloadUrl, frameUrl, API_BASE } from '@/lib/api';

type Format = '16:9' | '9:16';
type Scene = 'intro' | 'drums' | 'bass' | 'vocals' | 'other' | 'combination' | 'final' | 'all';

const SCENES: { id: Scene; label: string }[] = [
  { id: 'drums', label: 'Drums / Beat' },
  { id: 'bass', label: 'Bass' },
  { id: 'vocals', label: 'Vocals' },
  { id: 'other', label: 'Other Instruments' },
  { id: 'combination', label: 'Combination' },
  { id: 'final', label: 'Final Combined' },
  { id: 'all', label: 'All Layers' },
];

const STEM_COLORS: Record<string, string> = {
  drums: '#3B82F6',
  bass: '#A855F7',
  vocals: '#06B6D4',
  other: '#10B981',
  combined: '#F8FAFC',
  original: '#94A3B8',
};

function fmtTime(s: number) {
  if (!isFinite(s) || s < 0) s = 0;
  const m = Math.floor(s / 60);
  const sec = Math.floor(s % 60);
  return `${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}`;
}

function fmtBytes(n: number) {
  if (!n) return '0 B';
  const u = ['B','KB','MB','GB'];
  let i = 0; let v = n;
  while (v >= 1024 && i < u.length-1) { v/=1024; i++; }
  return `${v.toFixed(i===0?0:1)} ${u[i]}`;
}

export default function Page() {
  const [file, setFile] = useState<File | null>(null);
  const [job, setJob] = useState<any>(null);
  const [analysis, setAnalysis] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [format, setFormat] = useState<Format>('16:9');
  const [scene, setScene] = useState<Scene>('final');
  const [playing, setPlaying] = useState(false);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState(1);
  const [previewMode, setPreviewMode] = useState<'canvas' | 'server'>('canvas');
  const [renderFps, setRenderFps] = useState(30);
  const [activeTab, setActiveTab] = useState<'dashboard'|'analysis'|'functions'|'studio'|'export'|'settings'>('dashboard');
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const rafRef = useRef<number | null>(null);
  const pollRef = useRef<any>(null);

  const jobId = job?.id;

  const loadJob = useCallback(async (id: string) => {
    const j = await getJob(id);
    setJob(j);
    if (j.duration) setDuration(j.duration);
    if (j.analysis_ready || j.status === 'complete' || j.stage === 'render_complete') {
      try {
        const a = await getAnalysis(id);
        setAnalysis(a);
        if (a?.duration) setDuration(a.duration);
      } catch {}
    }
    return j;
  }, []);

  // polling
  useEffect(() => {
    if (!jobId) return;
    const tick = async () => {
      try {
        const j = await getJob(jobId);
        setJob(j);
        if (j.duration) setDuration(j.duration);
        if ((j.analysis_ready || j.status === 'complete' || j.stage === 'render_complete') && !analysis) {
          try { const a = await getAnalysis(jobId); setAnalysis(a); if (a?.duration) setDuration(a.duration); } catch {}
        }
        if (j.stage === 'render_complete' || j.stage === 'render_error' || (j.stage === 'complete' && !j.render?.status?.includes('running'))) {
          // keep polling lightly but ok
        }
      } catch {}
    };
    tick();
    pollRef.current = setInterval(tick, 1500);
    return () => { if (pollRef.current) clearInterval(pollRef.current); };
  }, [jobId, analysis]);

  const onUpload = async () => {
    if (!file) return;
    setError(null); setBusy('Uploading...');
    try {
      const j = await uploadAudio(file);
      setJob(j);
      setAnalysis(null);
      setActiveTab('dashboard');
      if (j.duration) setDuration(j.duration);
    } catch (e: any) {
      setError(e.message || String(e));
    } finally { setBusy(null); }
  };

  const onAnalyze = async () => {
    if (!jobId) return;
    setError(null); setBusy('Starting analysis...');
    try {
      await startAnalysis(jobId);
      setActiveTab('analysis');
      await loadJob(jobId);
    } catch (e: any) {
      setError(e.message || String(e));
    } finally { setBusy(null); }
  };

  const onRender = async () => {
    if (!jobId) return;
    setError(null); setBusy('Starting render...');
    try {
      await startRender(jobId, format, renderFps);
      setActiveTab('export');
      await loadJob(jobId);
    } catch (e: any) {
      setError(e.message || String(e));
    } finally { setBusy(null); }
  };

  // audio sync
  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.playbackRate = speed;
  }, [speed]);

  const togglePlay = async () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) {
      await audio.play();
      setPlaying(true);
    } else {
      audio.pause();
      setPlaying(false);
    }
  };

  const onSeek = (t: number) => {
    const audio = audioRef.current;
    if (audio) audio.currentTime = t;
    setCurrentTime(t);
  };

  // animation loop for canvas
  useEffect(() => {
    const loop = () => {
      const audio = audioRef.current;
      if (audio) {
        setCurrentTime(audio.currentTime);
        if (!audio.paused) setPlaying(true);
        if (audio.paused) setPlaying(false);
      }
      drawCanvas();
      rafRef.current = requestAnimationFrame(loop);
    };
    rafRef.current = requestAnimationFrame(loop);
    return () => { if (rafRef.current) cancelAnimationFrame(rafRef.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysis, scene, format, currentTime, duration]);

  const getSeries = (name: string) => {
    if (!analysis) return null;
    if (name === 'combined') return analysis.combined;
    if (name === 'original') return analysis.original;
    return analysis.stems?.[name];
  };

  const windowSamples = (series: any, t: number, windowSec: number, xRange: number) => {
    const wave: number[] = series?.waveform || [];
    const times: number[] = series?.times || [];
    const n = wave.length;
    if (n < 2 || !times.length) return [] as {x:number;y:number}[];
    const dur = times[times.length - 1] || 1;
    let t0 = t - windowSec/2;
    let t1 = t + windowSec/2;
    if (t0 < 0) { t1 -= t0; t0 = 0; }
    if (t1 > dur) { t0 -= (t1 - dur); t1 = dur; }
    if (t0 < 0) t0 = 0;
    const i0 = Math.max(0, Math.min(n-2, Math.floor((t0/dur)*(n-1))));
    const i1 = Math.max(i0+2, Math.min(n-1, Math.floor((t1/dur)*(n-1))));
    const out: {x:number;y:number}[] = [];
    const span = (t1-t0) || 1;
    for (let i=i0;i<=i1;i++) {
      const tt = times[i];
      const x = -xRange + 2*xRange*((tt-t0)/span);
      out.push({x, y: wave[i]});
    }
    return out;
  };

  const drawCanvas = () => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0,0,W,H);
    ctx.fillStyle = '#0C1222';
    ctx.fillRect(0,0,W,H);

    // graph area
    const padL = 65, padR = 30, padT = 45, padB = 55;
    const gx0 = padL, gy0 = padT, gx1 = W - padR, gy1 = H - padB;
    const gw = gx1-gx0, gh = gy1-gy0;
    const gcx = (gx0+gx1)/2, gcy = (gy0+gy1)/2;
    const xRange = 10, yRange = 1;
    const toPx = (x:number,y:number) => [gcx + (x/xRange)*(gw/2), gcy - (y/yRange)*(gh/2)] as const;

    // grid
    ctx.strokeStyle = '#24324A';
    ctx.lineWidth = 1;
    for (let xv=-10; xv<=10; xv+=2) {
      const [px] = toPx(xv,0);
      ctx.beginPath(); ctx.moveTo(px,gy0); ctx.lineTo(px,gy1); ctx.stroke();
    }
    for (let yv=-1; yv<=1; yv+=0.25) {
      const [,py] = toPx(0,yv);
      ctx.beginPath(); ctx.moveTo(gx0,py); ctx.lineTo(gx1,py); ctx.stroke();
    }

    // axes
    ctx.strokeStyle = '#B8C7E0';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(gx0,gcy); ctx.lineTo(gx1,gcy); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(gcx,gy0); ctx.lineTo(gcx,gy1); ctx.stroke();
    // arrows
    const ah = 8;
    ctx.fillStyle = '#B8C7E0';
    ctx.beginPath(); ctx.moveTo(gx1,gcy); ctx.lineTo(gx1-ah,gcy-ah/2); ctx.lineTo(gx1-ah,gcy+ah/2); ctx.fill();
    ctx.beginPath(); ctx.moveTo(gx0,gcy); ctx.lineTo(gx0+ah,gcy-ah/2); ctx.lineTo(gx0+ah,gcy+ah/2); ctx.fill();
    ctx.beginPath(); ctx.moveTo(gcx,gy0); ctx.lineTo(gcx-ah/2,gy0+ah); ctx.lineTo(gcx+ah/2,gy0+ah); ctx.fill();
    ctx.beginPath(); ctx.moveTo(gcx,gy1); ctx.lineTo(gcx-ah/2,gy1-ah); ctx.lineTo(gcx+ah/2,gy1-ah); ctx.fill();

    // ticks/labels
    ctx.fillStyle = '#94A3B8';
    ctx.font = '12px ui-monospace, SFMono-Regular, Menlo, monospace';
    ctx.textAlign = 'center';
    for (let xv=-10; xv<=10; xv+=2) {
      const [px] = toPx(xv,0);
      if (xv===0) { ctx.fillText('0', px+8, gcy+14); continue; }
      ctx.fillText(String(xv), px, gcy+16);
    }
    ctx.textAlign = 'right';
    for (let yv=-1; yv<=1; yv+=0.25) {
      if (Math.abs(yv) < 0.001) continue;
      const [,py] = toPx(0,yv);
      ctx.fillText(yv.toFixed(2).replace(/\.00$/,'').replace(/(\.\d)0$/,'$1'), gcx-8, py+4);
    }
    // axis names
    ctx.fillStyle = '#E2E8F0';
    ctx.font = '14px sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('t (time window)', gx1-110, gcy+28);
    ctx.fillText('A (amplitude)', gcx+10, gy0+14);
    // quadrants
    ctx.fillStyle = '#475569';
    ctx.font = '11px sans-serif';
    ctx.fillText('I (+,+)', gcx+gw*0.2, gcy-gh*0.28);
    ctx.fillText('II (-,+)', gcx-gw*0.35, gcy-gh*0.28);
    ctx.fillText('III (-,-)', gcx-gw*0.38, gcy+gh*0.28);
    ctx.fillText('IV (+,-)', gcx+gw*0.2, gcy+gh*0.28);

    // origin
    ctx.strokeStyle = '#FFFFFF';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(gcx,gcy,4,0,Math.PI*2); ctx.stroke();

    // plot
    const windowSec = scene === 'final' || scene === 'intro' ? Math.min(duration || 15, 15) : 10;
    const names: string[] = scene === 'all' ? ['drums','bass','vocals','other','combined']
      : scene === 'combination' ? ['drums','bass','vocals','other','combined']
      : scene === 'intro' ? ['original']
      : [scene];

    if (analysis) {
      for (const name of names) {
        const s = getSeries(name);
        if (!s) continue;
        const pts = windowSamples(s, currentTime, windowSec, xRange);
        if (pts.length < 2) continue;
        ctx.strokeStyle = STEM_COLORS[name] || '#fff';
        ctx.lineWidth = name === scene || name === 'combined' ? 2.5 : 1.5;
        ctx.globalAlpha = (scene === 'combination' && name !== 'combined') ? 0.55 : 1;
        ctx.beginPath();
        pts.forEach((p, i) => {
          const y = Math.max(-yRange, Math.min(yRange, p.y));
          const [px,py] = toPx(p.x, y);
          if (i===0) ctx.moveTo(px,py); else ctx.lineTo(px,py);
        });
        ctx.stroke();
        ctx.globalAlpha = 1;
      }
    } else {
      ctx.fillStyle = '#64748B';
      ctx.font = '16px sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Upload and analyze audio to see the mathematical visualization.', W/2, H/2 - 10);
    }

    // playhead at center (t=current)
    ctx.strokeStyle = '#FACC15';
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(gcx, gy0); ctx.lineTo(gcx, gy1); ctx.stroke();
    ctx.fillStyle = '#FACC15';
    ctx.font = '12px ui-monospace, monospace';
    ctx.textAlign = 'left';
    ctx.fillText(`t = ${currentTime.toFixed(2)}s`, gcx+8, gy0+16);

    // title
    ctx.fillStyle = '#E2E8F0';
    ctx.font = '16px sans-serif';
    ctx.textAlign = 'left';
    const titles: Record<string,string> = {
      intro:'Original signal', drums:'Drums / Beat — D(t)', bass:'Bass — B(t)', vocals:'Vocals — V(t)', other:'Other Instruments — O(t)', combination:'Combination — F(t)=D(t)+B(t)+V(t)+O(t)', final:'Final Combined — F(t)', all:'All Functions'
    };
    ctx.fillText(titles[scene] || scene, 16, 24);
  };

  const currentSeries = useMemo(() => {
    if (!analysis) return null;
    if (scene === 'final' || scene === 'combination' || scene === 'all' || scene === 'intro') return analysis.combined;
    return analysis.stems?.[scene] || null;
  }, [analysis, scene]);

  const renderStatus = job?.render;

  return (
    <div className="min-h-screen bg-bg">
      <div className="border-b border-line/70 bg-[#0B1222]/90 backdrop-blur sticky top-0 z-20">
        <div className="mx-auto max-w-[1600px] px-5 py-4 flex items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-3">
              <div className="h-9 w-9 rounded-lg bg-indigo-500/20 border border-indigo-400/30 flex items-center justify-center text-indigo-300 font-mono">∑</div>
              <div>
                <h1 className="text-lg font-semibold tracking-tight text-white">Function Music Visualizer</h1>
                <p className="text-xs text-slate-400">Transform music into mathematical signals, functions, and synchronized video.</p>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-3 text-xs text-slate-400">
            <span className="px-2 py-1 rounded bg-slate-800/80 border border-slate-700">API: {API_BASE}</span>
            {job?.id && <span className="px-2 py-1 rounded bg-slate-800/80 border border-slate-700">Job: {job.id}</span>}
          </div>
        </div>
      </div>

      <div className="mx-auto max-w-[1600px] px-5 py-6 grid grid-cols-12 gap-5">
        {/* Sidebar */}
        <aside className="col-span-12 lg:col-span-2">
          <div className="bg-panel border border-line rounded-xl p-3 sticky top-24">
            <nav className="space-y-1">
              {[
                ['dashboard','Dashboard / Upload'],
                ['analysis','Audio Analysis'],
                ['functions','Mathematical Functions'],
                ['studio','Visualization Studio'],
                ['export','Video Preview & Export'],
                ['settings','Settings'],
              ].map(([id,label]) => (
                <button key={id} onClick={()=>setActiveTab(id as any)}
                  className={`w-full text-left px-3 py-2 rounded-lg text-sm transition ${activeTab===id ? 'bg-indigo-500/20 text-indigo-200 border border-indigo-400/30' : 'text-slate-300 hover:bg-slate-800/70 border border-transparent'}`}>
                  {label}
                </button>
              ))}
            </nav>
            <div className="mt-4 pt-4 border-t border-line text-xs text-slate-400 space-y-2">
              <div><span className="text-slate-500">Status:</span> <span className="text-slate-200">{job?.status || 'no job'}</span></div>
              <div><span className="text-slate-500">Stage:</span> <span className="text-slate-200">{job?.stage || '-'}</span></div>
              <div><span className="text-slate-500">Progress:</span> <span className="text-slate-200">{job?.progress ?? 0}%</span></div>
              {job?.message && <div className="text-slate-300 leading-relaxed">{job.message}</div>}
              {job?.error && <div className="text-rose-300 leading-relaxed">Error: {job.error}</div>}
            </div>
          </div>
        </aside>

        {/* Main */}
        <main className="col-span-12 lg:col-span-10 space-y-5">
          {error && <div className="bg-rose-950/40 border border-rose-700/50 text-rose-200 rounded-xl px-4 py-3 text-sm">{error}</div>}

          {/* Upload / Dashboard */}
          {(activeTab === 'dashboard' || activeTab === 'analysis') && (
            <section className="bg-panel border border-line rounded-xl p-5">
              <div className="flex items-center justify-between gap-4 mb-4">
                <div>
                  <h2 className="text-white font-semibold">Audio Upload & Analysis</h2>
                  <p className="text-sm text-slate-400">Upload a real audio file (MP3/WAV/FLAC/M4A), preview it, then run actual analysis.</p>
                </div>
                <div className="text-xs text-slate-400">Max 200MB • Formats: MP3, WAV, FLAC, M4A</div>
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
                <div className="xl:col-span-2">
                  <label
                    className="block border border-dashed border-slate-600 rounded-xl p-6 bg-slate-900/30 hover:bg-slate-900/50 transition cursor-pointer"
                    onDragOver={(e)=>{e.preventDefault(); e.stopPropagation();}}
                    onDrop={(e)=>{e.preventDefault(); e.stopPropagation(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f);}}
                  >
                    <input type="file" accept=".mp3,.wav,.flac,.m4a,.ogg,.aac,audio/*" className="hidden" onChange={(e)=>setFile(e.target.files?.[0] || null)} />
                    <div className="text-center">
                      <div className="text-slate-200 font-medium">Drag & drop audio here, or click to browse</div>
                      <div className="text-sm text-slate-400 mt-2">{file ? `Selected: ${file.name} (${fmtBytes(file.size)})` : 'No file selected'}</div>
                      <div className="text-xs text-slate-500 mt-2">Supported: MP3, WAV, FLAC, M4A</div>
                    </div>
                  </label>
                  <div className="flex flex-wrap gap-3 mt-4">
                    <button onClick={onUpload} disabled={!file || busy==='Uploading...'} className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium">
                      {busy==='Uploading...' ? 'Uploading...' : 'Upload Audio'}
                    </button>
                    <button onClick={onAnalyze} disabled={!jobId || job?.status==='analyzing' || job?.status==='separating'} className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-sm font-medium">
                      {job?.status==='analyzing' ? 'Analyzing...' : 'Analyze Audio'}
                    </button>
                    <button onClick={()=>{ if(audioRef.current){ audioRef.current.pause(); audioRef.current.currentTime=0; setCurrentTime(0);} }} disabled={!jobId} className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-slate-200 text-sm">
                      Reset Playback
                    </button>
                    {jobId && <button onClick={()=>loadJob(jobId)} className="px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-sm">Refresh Status</button>}
                  </div>

                  {/* Progress */}
                  {job && (
                    <div className="mt-4">
                      <div className="flex justify-between text-xs text-slate-400 mb-1">
                        <span>{job.stage || 'status'} — {job.message || ''}</span>
                        <span>{job.progress ?? 0}%</span>
                      </div>
                      <div className="h-2 bg-slate-800 rounded-full overflow-hidden border border-slate-700">
                        <div className="h-full bg-indigo-500 transition-all" style={{width: `${Math.max(0, Math.min(100, job.progress||0))}%`}} />
                      </div>
                    </div>
                  )}
                </div>

                <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                  <div className="text-sm font-medium text-slate-200 mb-3">File / Metadata</div>
                  <dl className="space-y-2 text-sm">
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Name</dt><dd className="text-slate-200 text-right truncate">{job?.filename || file?.name || '-'}</dd></div>
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Size</dt><dd className="text-slate-200">{fmtBytes(job?.file_size || file?.size || 0)}</dd></div>
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Duration</dt><dd className="text-slate-200">{fmtTime(job?.duration || duration || 0)}</dd></div>
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Sample rate</dt><dd className="text-slate-200">{job?.sample_rate ? `${job.sample_rate} Hz` : (analysis?.sample_rate ? `${analysis.sample_rate} Hz` : '-')}</dd></div>
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Channels</dt><dd className="text-slate-200">{job?.channels ?? analysis?.channels ?? '-'}</dd></div>
                    <div className="flex justify-between gap-3"><dt className="text-slate-400">Separation</dt><dd className="text-slate-200 text-right">{analysis?.separation_method || '-'}</dd></div>
                  </dl>
                </div>
              </div>

              {/* Original audio player */}
              <div className="mt-5 bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                <div className="flex items-center justify-between gap-4 mb-3">
                  <div>
                    <div className="text-sm font-medium text-slate-200">Original Audio Preview</div>
                    <div className="text-xs text-slate-400">Playback is synchronized with the graph playback indicator.</div>
                  </div>
                  <div className="text-xs text-slate-400">{fmtTime(currentTime)} / {fmtTime(duration || job?.duration || 0)}</div>
                </div>
                {jobId ? (
                  <audio
                    ref={audioRef}
                    src={audioUrl(jobId, 'original')}
                    onLoadedMetadata={(e)=>{ const d = (e.target as HTMLAudioElement).duration; if (isFinite(d)) setDuration(d); }}
                    onTimeUpdate={(e)=>setCurrentTime((e.target as HTMLAudioElement).currentTime)}
                    onPlay={()=>setPlaying(true)}
                    onPause={()=>setPlaying(false)}
                    onEnded={()=>setPlaying(false)}
                    controls
                    className="w-full"
                  />
                ) : (
                  <div className="text-sm text-slate-500">Upload an audio file to enable playback.</div>
                )}
              </div>
            </section>
          )}

          {/* Stems */}
          {(activeTab === 'analysis' || activeTab === 'functions') && (
            <section className="bg-panel border border-line rounded-xl p-5">
              <div className="flex items-center justify-between mb-4">
                <div>
                  <h2 className="text-white font-semibold">Stem Separation & Components</h2>
                  <p className="text-sm text-slate-400">Real separated components (or honest fallback) with per-stem metrics and audio playback.</p>
                </div>
                {analysis?.separation_note && <div className="text-xs text-slate-400 max-w-xl text-right">{analysis.separation_note}</div>}
              </div>

              {!analysis ? (
                <div className="text-sm text-slate-500">Run analysis to see separated stems.</div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
                  {['drums','bass','vocals','other'].map((name) => {
                    const s = analysis.stems?.[name];
                    if (!s) return null;
                    return (
                      <div key={name} className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                        <div className="flex items-center gap-2 mb-2">
                          <span className="h-3 w-3 rounded-full" style={{background: STEM_COLORS[name]}} />
                          <div className="font-medium text-slate-100">{s.name}</div>
                        </div>
                        <div className="text-xs text-slate-400 space-y-1 mb-3">
                          <div>RMS: {s.rms?.toFixed?.(4)}</div>
                          <div>Peak: {s.peak?.toFixed?.(4)}</div>
                          <div>Dominant: {(s.dominant_frequencies||[]).slice(0,3).map((f:number)=>`${Number(f).toFixed(0)}Hz`).join(', ') || 'n/a'}</div>
                          {s.tempo_bpm ? <div>Tempo: {Number(s.tempo_bpm).toFixed(1)} BPM</div> : null}
                        </div>
                        <audio controls src={`${API_BASE}${s.audio_url}`} className="w-full h-8" />
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* Functions */}
          {(activeTab === 'functions' || activeTab === 'studio') && (
            <section className="bg-panel border border-line rounded-xl p-5">
              <div className="mb-4">
                <h2 className="text-white font-semibold">Mathematical Functions (derived from real audio)</h2>
                <p className="text-sm text-slate-400">Each component is represented by its actual signal <code>x[n]</code> and an analytical model. The combined function is the sum of separated signals.</p>
              </div>
              {!analysis ? (
                <div className="text-sm text-slate-500">Run analysis to see formulas.</div>
              ) : (
                <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
                  {['drums','bass','vocals','other'].map((name) => {
                    const s = analysis.stems?.[name];
                    if (!s) return null;
                    return (
                      <div key={name} className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                        <div className="flex items-center gap-2 mb-2">
                          <span className="h-3 w-3 rounded-full" style={{background: STEM_COLORS[name]}} />
                          <div className="font-medium text-white">{s.name}</div>
                        </div>
                        <div className="font-mono text-sm text-slate-200 space-y-1">
                          <div>{s.formula?.time_domain}</div>
                          <div className="text-slate-300">{s.formula?.model}</div>
                        </div>
                        <div className="text-xs text-slate-400 mt-2">{s.formula?.note}</div>
                      </div>
                    );
                  })}
                  <div className="bg-slate-900/40 border border-indigo-500/30 rounded-xl p-4 xl:col-span-2">
                    <div className="flex items-center gap-2 mb-2">
                      <span className="h-3 w-3 rounded-full" style={{background: STEM_COLORS.combined}} />
                      <div className="font-medium text-white">Combined Function</div>
                    </div>
                    <div className="font-mono text-sm text-slate-200 space-y-1">
                      <div>{analysis.combined?.formula?.time_domain}</div>
                      <div>{analysis.combined?.formula?.model}</div>
                    </div>
                    <div className="text-xs text-slate-400 mt-2">{analysis.combined?.formula?.note}</div>
                    <div className="text-xs text-slate-500 mt-2">Reconstruction relative RMSE (sum vs original, analysis window): {analysis.combined?.reconstruction_relative_rmse}</div>
                  </div>
                </div>
              )}
            </section>
          )}

          {/* Visualization Studio */}
          {(activeTab === 'studio' || activeTab === 'export' || activeTab === 'dashboard') && (
            <section className="bg-panel border border-line rounded-xl p-5">
              <div className="flex flex-wrap items-center justify-between gap-4 mb-4">
                <div>
                  <h2 className="text-white font-semibold">Visualization Studio (Live Preview)</h2>
                  <p className="text-sm text-slate-400">Cartesian plane centered at (0,0) with all four quadrants. Graph animates from real audio data and syncs to playback.</p>
                </div>
                <div className="flex flex-wrap gap-2 items-center">
                  <select value={scene} onChange={(e)=>setScene(e.target.value as Scene)} className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm">
                    {SCENES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
                  </select>
                  <select value={format} onChange={(e)=>setFormat(e.target.value as Format)} className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm">
                    <option value="16:9">16:9 Landscape (1920×1080)</option>
                    <option value="9:16">9:16 Portrait (1080×1920)</option>
                  </select>
                  <select value={speed} onChange={(e)=>setSpeed(Number(e.target.value))} className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-sm">
                    <option value={0.5}>0.5×</option>
                    <option value={1}>1×</option>
                    <option value={1.5}>1.5×</option>
                    <option value={2}>2×</option>
                  </select>
                  <button onClick={togglePlay} disabled={!jobId} className="px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium">
                    {playing ? 'Pause' : 'Play'}
                  </button>
                </div>
              </div>

              <div className={`grid ${format === '16:9' ? 'grid-cols-1' : 'grid-cols-1 xl:grid-cols-[420px_1fr]'} gap-5`}>
                <div className={format === '9:16' ? 'mx-auto w-full max-w-[420px]' : ''}>
                  <div className="bg-black/40 border border-slate-800 rounded-xl p-2">
                    <canvas
                      ref={canvasRef}
                      width={format === '16:9' ? 1280 : 720}
                      height={format === '16:9' ? 720 : 1280}
                      className="w-full h-auto rounded-lg bg-[#0C1222]"
                    />
                  </div>
                  <div className="mt-3 flex items-center gap-3">
                    <input type="range" min={0} max={Math.max(duration || job?.duration || 0, 0.1)} step={0.01} value={Math.min(currentTime, duration || 9999)} onChange={(e)=>onSeek(Number(e.target.value))} className="w-full" />
                    <div className="text-xs text-slate-400 w-24 text-right">{fmtTime(currentTime)} / {fmtTime(duration || 0)}</div>
                  </div>
                </div>

                <div className="space-y-4">
                  <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                    <div className="text-sm font-medium text-white mb-2">Current Function Details</div>
                    {currentSeries ? (
                      <div className="space-y-2 text-sm">
                        <div className="text-slate-300"><span className="text-slate-500">Name:</span> {currentSeries.name || currentSeries.formula?.name}</div>
                        <div className="font-mono text-slate-200">{currentSeries.formula?.time_domain}</div>
                        <div className="font-mono text-slate-300 text-xs">{currentSeries.formula?.model}</div>
                        <div className="grid grid-cols-2 gap-2 mt-2 text-xs">
                          <div className="bg-slate-950/50 border border-slate-800 rounded p-2"><div className="text-slate-500">RMS</div><div className="text-slate-200">{Number(currentSeries.rms||0).toFixed(5)}</div></div>
                          <div className="bg-slate-950/50 border border-slate-800 rounded p-2"><div className="text-slate-500">Peak</div><div className="text-slate-200">{Number(currentSeries.peak||0).toFixed(5)}</div></div>
                          <div className="bg-slate-950/50 border border-slate-800 rounded p-2"><div className="text-slate-500">Tempo</div><div className="text-slate-200">{currentSeries.tempo_bpm ? `${Number(currentSeries.tempo_bpm).toFixed(1)} BPM` : 'n/a'}</div></div>
                          <div className="bg-slate-950/50 border border-slate-800 rounded p-2"><div className="text-slate-500">Current t</div><div className="text-slate-200">{currentTime.toFixed(2)} s</div></div>
                        </div>
                        <div className="text-xs text-slate-400">
                          <span className="text-slate-500">Dominant frequencies:</span> {(currentSeries.dominant_frequencies||[]).slice(0,5).map((f:number)=>`${Number(f).toFixed(1)} Hz`).join(', ') || 'n/a'}
                        </div>
                      </div>
                    ) : <div className="text-sm text-slate-500">Analyze audio to see function details.</div>}
                  </div>

                  <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                    <div className="text-sm font-medium text-white mb-2">Legend / Components</div>
                    <div className="space-y-2 text-sm">
                      {[['drums','Drums / Beat D(t)'],['bass','Bass B(t)'],['vocals','Vocals V(t)'],['other','Other O(t)'],['combined','Combined F(t)']].map(([k,label]) => (
                        <div key={k} className="flex items-center gap-2">
                          <span className="h-3 w-3 rounded-full" style={{background: STEM_COLORS[k]}} />
                          <span className="text-slate-300">{label}</span>
                        </div>
                      ))}
                    </div>
                    <div className="mt-3 text-xs text-slate-500 leading-relaxed">
                      Coordinate system: Cartesian plane centered at origin (0,0). X = time window, Y = signed amplitude. All four quadrants visible. Negative amplitudes render below the X-axis.
                    </div>
                  </div>

                  <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                    <div className="text-sm font-medium text-white mb-2">Server Frame Preview (exact renderer)</div>
                    <p className="text-xs text-slate-400 mb-3">This uses the same backend renderer as MP4 export. Useful to verify the final layout.</p>
                    {jobId && analysis ? (
                      <img
                        src={frameUrl(jobId, currentTime, format, scene === 'all' ? 'all' : scene, 960)}
                        alt="Server-rendered preview frame"
                        className="w-full rounded-lg border border-slate-800 bg-black"
                      />
                    ) : (
                      <div className="text-sm text-slate-500">Available after analysis.</div>
                    )}
                  </div>
                </div>
              </div>
            </section>
          )}

          {/* Export */}
          {(activeTab === 'export' || activeTab === 'settings') && (
            <section className="bg-panel border border-line rounded-xl p-5">
              <div className="flex items-center justify-between gap-4 mb-4">
                <div>
                  <h2 className="text-white font-semibold">Video Export Center</h2>
                  <p className="text-sm text-slate-400">Render a synchronized MP4 using the real analysis data and original audio.</p>
                </div>
              </div>

              <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
                <div className="bg-slate-900/40 border border-slate-800 rounded-xl p-4 space-y-4">
                  <div>
                    <label className="block text-sm text-slate-300 mb-1">Format</label>
                    <select value={format} onChange={(e)=>setFormat(e.target.value as Format)} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm">
                      <option value="16:9">Landscape 16:9 (1920×1080)</option>
                      <option value="9:16">Portrait 9:16 (1080×1920)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-sm text-slate-300 mb-1">Frame rate</label>
                    <select value={renderFps} onChange={(e)=>setRenderFps(Number(e.target.value))} className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-sm">
                      <option value={30}>30 FPS (default)</option>
                      <option value={60}>60 FPS</option>
                      <option value={24}>24 FPS</option>
                    </select>
                  </div>
                  <div className="text-xs text-slate-400 space-y-1">
                    <div>Video codec: H.264 (libx264)</div>
                    <div>Audio codec: AAC 192k</div>
                    <div>Output: MP4 with faststart</div>
                    <div>Audio source: original uploaded track</div>
                  </div>
                  <button onClick={onRender} disabled={!analysis || job?.status === 'rendering'} className="w-full px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-sm font-medium">
                    {job?.status === 'rendering' ? 'Rendering...' : `Render ${format} MP4`}
                  </button>
                  {renderStatus?.output && renderStatus?.status === 'complete' && (
                    <a href={downloadUrl(jobId)} className="block text-center w-full px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-medium">
                      Download MP4
                    </a>
                  )}
                </div>

                <div className="xl:col-span-2 bg-slate-900/40 border border-slate-800 rounded-xl p-4">
                  <div className="text-sm font-medium text-white mb-3">Render Status</div>
                  {!job?.render ? (
                    <div className="text-sm text-slate-500">No render started yet.</div>
                  ) : (
                    <div className="space-y-3">
                      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
                        <div className="bg-slate-950/50 border border-slate-800 rounded p-3"><div className="text-slate-500 text-xs">Status</div><div className="text-slate-200">{job.render.status}</div></div>
                        <div className="bg-slate-950/50 border border-slate-800 rounded p-3"><div className="text-slate-500 text-xs">Format</div><div className="text-slate-200">{job.render.format}</div></div>
                        <div className="bg-slate-950/50 border border-slate-800 rounded p-3"><div className="text-slate-500 text-xs">FPS</div><div className="text-slate-200">{job.render.fps}</div></div>
                        <div className="bg-slate-950/50 border border-slate-800 rounded p-3"><div className="text-slate-500 text-xs">Progress</div><div className="text-slate-200">{job.render.progress ?? 0}%</div></div>
                      </div>
                      <div className="h-2 bg-slate-800 rounded-full overflow-hidden border border-slate-700">
                        <div className="h-full bg-emerald-500 transition-all" style={{width: `${Math.max(0, Math.min(100, job.render.progress||0))}%`}} />
                      </div>
                      <div className="text-xs text-slate-400">{job.message}</div>
                      {job.render.output && <div className="text-xs text-slate-500 break-all">Output: {job.render.output}</div>}
                    </div>
                  )}

                  <div className="mt-6 border-t border-slate-800 pt-4">
                    <div className="text-sm font-medium text-white mb-2">Settings / Notes</div>
                    <ul className="text-xs text-slate-400 space-y-1 list-disc pl-5">
                      <li>Analysis and rendering run as background jobs; the UI polls status.</li>
                      <li>Separation uses Demucs when available; otherwise an explicit HPSS/band approximation fallback is used.</li>
                      <li>Mathematical signals are computed from real audio samples (FFT/STFT/RMS/onset detection).</li>
                      <li>Cartesian graph uses origin (0,0) at center with all four quadrants and signed amplitude.</li>
                      <li>Video duration follows the original audio duration; audio is not cut off.</li>
                    </ul>
                  </div>
                </div>
              </div>
            </section>
          )}
        </main>
      </div>
    </div>
  );
}
