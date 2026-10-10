"""Synthetic long-media smoke in a temporary directory. Never opens production jobs.

Usage: python -B scripts/validate_minimal_scale.py --duration 3600 --cuts 600
Low resolution deliberately isolates graph/timeline scale from HD encoding performance.
"""
import argparse
import json
import math
import struct
import sys
import tempfile
import time
import wave
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from video_editor import media
from video_editor.jobs import Jobs
from video_editor.models import PrepareConfig
from video_editor.timeline import digest,build_timeline
from video_editor.transcription import normalize
from video_editor.export.service import Exports
from video_editor.export.renderer import DEFAULT_CONFIG
from video_editor.worker import Worker


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--duration',type=int,default=3600)
    parser.add_argument('--cuts',type=int,default=600)
    parser.add_argument('--codec',choices=['libx264','h264_nvenc'],default='libx264')
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    if args.duration<10 or not 1<=args.cuts<=args.duration//2:
        parser.error('Use duração >=10 e entre 1 e duração/2 cortes.')
    with tempfile.TemporaryDirectory(prefix='VideoEditor-scale-') as directory:
        root=Path(directory)
        sources=root/'sources';sources.mkdir()
        wav=sources/'pulse.wav'
        points=[.5,args.duration//2+.5,args.duration-1.5]
        seconds={int(p) for p in points}
        chunk=bytearray()
        for i in range(16000):
            t=i/16000
            sample=int(28000*math.sin(2*math.pi*700*t)) if .5<=t<.62 else 0
            chunk.extend(struct.pack('<h',sample))
        with wave.open(str(wav),'wb') as handle:
            handle.setparams((1,2,16000,0,'NONE','not compressed'))
            for sec in range(args.duration):
                handle.writeframesraw(chunk if sec in seconds else b'\x00\x00'*16000)
        source=sources/'long.mp4'
        print('GENERATING',args.duration,'seconds',flush=True)
        expr='+'.join(f'between(t,{p},{p+.12})' for p in points)
        media.run(['ffmpeg','-nostdin','-y','-v','error','-f','lavfi','-i',f'color=black:s=160x90:r=30:d={args.duration}',
                   '-i',str(wav),'-vf',f"drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='{expr}'",
                   '-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','aac','-t',str(args.duration),str(source)])
        before=(source.stat().st_size,source.stat().st_mtime_ns,file_hash(source))
        jobs=Jobs(root/'jobs',sources)
        job=jobs.create(source,PrepareConfig().model_dump());jid=job['job_id']
        jobs.update(jid,state='ready',stage='ready',media=media.probe(source))
        transcript=normalize([dict(start=p,end=p+.12,text=f'Pulso {i}',words=[dict(word='Pulso',start=p,end=p+.12)])
                              for i,p in enumerate(points)],job['source'])
        cuts=[]
        for i in range(args.cuts):
            start=1+i*((args.duration-3)/args.cuts)
            if any(start-.5<=p<=start+.7 for p in points):
                continue
            cuts.append(dict(start=start,end=start+.2,origin='human'))
        jobs.write(jid,'transcript.json',transcript);jobs.write(jid,'suggestions.json',[])
        jobs.write(jid,'edit.json',dict(revision=0,transcript_hash=digest(transcript),cuts=cuts,protected=[],markers=[],undo=[],history=[]))
        worker=Worker();exports=Exports(jobs,worker,config=dict(DEFAULT_CONFIG,video_codec=args.codec))
        print('RENDERING',len(cuts),'cuts',flush=True)
        tick=time.monotonic();item=exports.request(jid,0);worker.queue.join();worker.close()
        metadata=exports.get(jid,item['render_id'])
        if metadata['state']!='complete':
            raise RuntimeError(metadata)
        prefix=f'exports/{item["render_id"]}'
        snapshot=jobs.read(jid,prefix+'/snapshot.json')
        from video_editor.timeline import source_to_output
        output=jobs.path(jid,prefix+'/video.mp4')
        # Probe both streams and pulse windows at start/middle/end, no huge rawvideo buffer.
        import numpy as np
        import subprocess
        pulse_errors=[]
        for point in points:
            expected=source_to_output(snapshot['timeline'],point)
            window=max(0,expected-.3)
            decoded=subprocess.run([media.binary('ffmpeg'),'-v','error','-ss',str(window),'-i',str(output),
                                    '-t','0.7','-an','-f','rawvideo','-pix_fmt','gray','-threads:v','1','-'],capture_output=True)
            if decoded.returncode:raise RuntimeError(decoded.stderr.decode('utf-8',errors='replace'))
            frames=decoded.stdout
            means=np.frombuffer(frames,dtype=np.uint8).reshape(-1,160*90).mean(axis=1)
            indices=np.flatnonzero(means>200)
            if not len(indices):raise AssertionError('Flash ausente.')
            visual=window+indices[0]/30
            sound=root/'window.wav'
            media.run(['ffmpeg','-nostdin','-y','-v','error','-ss',str(window),'-i',str(output),'-t','0.7','-vn','-ar','16000','-ac','1',str(sound)])
            with wave.open(str(sound),'rb') as handle:
                samples=np.frombuffer(handle.readframes(handle.getnframes()),dtype='<i2')
            indices=np.flatnonzero(np.abs(samples.astype(np.int32))>8000)
            if not len(indices):raise AssertionError('Pulso de áudio ausente.')
            audio=window+indices[0]/16000
            if abs(visual-audio)>1/30+.005 or abs(audio-expected)>.1:
                raise AssertionError(('Deriva',point,expected,visual,audio))
            pulse_errors.append(dict(source=point,expected=expected,video=visual,audio=audio))
        from video_editor.export.subtitles import cues
        subtitle_starts=[c['start'] for c in cues(snapshot['transcript'],snapshot['timeline'])]
        if any(abs(cue-pulse['expected'])>.1 for cue,pulse in zip(subtitle_starts,pulse_errors)) or len(subtitle_starts)!=len(points):
            raise AssertionError('Legendas divergem dos pulsos da timeline.')
        assert before==(source.stat().st_size,source.stat().st_mtime_ns,file_hash(source))
        graph_paths=list(output.parent.glob('filtergraph*.txt'))
        report=dict(source_duration=args.duration,source_resolution='160x90',cuts=len(cuts),keeps=len(snapshot['timeline']['keeps']),
                    graph_bytes=sum(p.stat().st_size for p in graph_paths),max_graph_bytes=max(p.stat().st_size for p in graph_paths),
                    elapsed_seconds=time.monotonic()-tick,export=metadata,pulses=pulse_errors,subtitle_starts=subtitle_starts,raw_unchanged=True)
        print(json.dumps(report,indent=2),flush=True)
        if args.report:
            from video_editor import storage
            from video_editor.safety import destination
            target=destination(args.report,Path(__file__).resolve().parents[1])
            storage.write(target,report)


def file_hash(path):
    from video_editor.jobs import file_digest
    return file_digest(path)


if __name__=='__main__':main()
