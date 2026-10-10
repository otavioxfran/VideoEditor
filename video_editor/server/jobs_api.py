from fastapi import APIRouter, HTTPException
from video_editor.media import LocalFileResponse as FileResponse
from video_editor.models import CreateJob, AutomaticJob, AutomaticOptions, RevisionRequest, AcceptanceRequest, EvaluationRequest
from video_editor import acceptance
from video_editor.safety import source_identity


def router(jobs, worker, pipeline, exports, automatic=None):
    api = APIRouter(prefix='/api')

    @api.get('/library')
    def library():
        return dict(sources=jobs.sources(), jobs=jobs.list())

    @api.get('/jobs')
    def list_jobs():
        return jobs.list()

    @api.post('/jobs', status_code=202)
    def create(request: CreateJob):
        info = jobs.create(request.source_path, request.config.model_dump())
        return enqueue(info['job_id'])

    @api.post('/automatic-jobs',status_code=202)
    def automatic_job(request: AutomaticJob):
        config=request.config.model_dump()
        if config['model']=='small' and config['batch_size']==1:
            from video_editor.performance import selected_batch
            from video_editor.settings import BASE_DIR
            config['batch_size']=selected_batch(BASE_DIR/'config/asr_calibration.local.json')
        info=jobs.create(request.source_path,config)
        automatic.request(info['job_id'],request.automatic.model_dump())
        return jobs.info(info['job_id'])

    @api.get('/jobs/{job_id}/automatic')
    def get_automatic(job_id: str):
        return dict(automatic.status(job_id),acceptance=acceptance.gate(jobs))

    @api.post('/jobs/{job_id}/automatic/review')
    def review_automatic(job_id: str,request: AcceptanceRequest):
        return acceptance.record(jobs,job_id,request.model_dump())

    @api.post('/jobs/{job_id}/automatic',status_code=202)
    def start_automatic(job_id: str,request: RevisionRequest):
        # Explicit retry retains this job's text permission, never reads ambient credentials.
        previous=automatic.status(job_id)
        options=previous.get('options',AutomaticOptions().model_dump())
        return automatic.request(job_id,options,request.expected_revision)

    @api.post('/jobs/{job_id}/automatic/evaluation', status_code=202)
    def evaluation_job(job_id: str, request: EvaluationRequest):
        return automatic.create_evaluation(job_id, request.expected_revision, request.send_text)

    def enqueue(job_id):
        with jobs.lock(job_id):
            jobs.validate(job_id)
            info = jobs.info(job_id)
            from video_editor.automatic import ACTIVE_STATES
            if automatic and automatic.status(job_id)['state'] in ACTIVE_STATES:
                raise HTTPException(409,'Edição automática em andamento.')
            if info['state'] not in ('created', 'failed', 'interrupted'):
                raise HTTPException(409, 'Job já preparado ou em processamento.')
            info.update(state='queued', stage='queued', error=None)
            jobs.write(job_id, 'job.json', info)
        try:
            worker.submit(pipeline.prepare, job_id)
        except Exception as error:
            jobs.update(job_id, state='failed', error=str(error))
            raise
        return info

    @api.get('/jobs/{job_id}')
    def get_job(job_id: str):
        info = jobs.info(job_id)
        try:
            if not info.get('legacy'):
                jobs.validate(job_id)
            info['source_error'] = None
        except (OSError, ValueError) as error:
            info['source_error'] = str(error)
        return info

    @api.post('/jobs/{job_id}/prepare', status_code=202)
    def prepare(job_id: str):
        return enqueue(job_id)

    @api.post('/jobs/{job_id}/migrate')
    def migrate(job_id: str):
        return jobs.migrate(job_id)

    @api.get('/jobs/{job_id}/media')
    def source_media(job_id: str):
        info = jobs.info(job_id)
        if info.get('legacy'):
            identity = source_identity(info['source']['path'])
            expected = info['source']
            if (identity['size'] != expected.get('size') or expected.get('mtime') is None or
                    abs(identity['mtime_ns'] / 1e9 - expected['mtime']) > .001):
                raise ValueError('Fonte legada alterada.')
            path = identity['path']
        else:
            path = jobs.validate(job_id)
            preview=info.get('preview')
            if preview:
                checkpoint=jobs.read(job_id,'media/checkpoint.json')
                if checkpoint['identity']!=preview['identity']:
                    raise ValueError('Proxy incompatível com a fonte.')
                path=jobs.path(job_id,preview['path'])
        return FileResponse(path, media_type='video/mp4', headers={'Cache-Control': 'no-store'})

    @api.get('/jobs/{job_id}/exports')
    def list_exports(job_id: str):
        return exports.list(job_id)

    @api.get('/jobs/{job_id}/exports/{render_id}')
    def get_export(job_id: str, render_id: str):
        return exports.get(job_id, render_id)

    @api.get('/jobs/{job_id}/exports/{render_id}/{filename}')
    def download(job_id: str, render_id: str, filename: str):
        if filename not in ('video.mp4', 'subtitles.srt'):
            raise HTTPException(404, 'Arquivo não encontrado.')
        metadata = exports.get(job_id, render_id)
        if metadata['state'] != 'complete' or metadata['status'] == 'missing':
            raise HTTPException(409, 'Exportação ainda não disponível.')
        path = jobs.path(job_id, f'exports/{render_id}/{filename}')
        return FileResponse(path, media_type='video/mp4' if filename.endswith('.mp4') else 'application/x-subrip',
                            filename=filename if filename.endswith('.srt') else None)

    @api.get('/jobs/{job_id}/historical/{filename}')
    def historical(job_id: str, filename: str):
        from pathlib import Path
        from video_editor.core.security import assert_safe_job_id
        assert_safe_job_id(filename)
        if Path(filename).suffix.lower() not in ('.mp4','.srt'):
            raise HTTPException(404,'Arquivo histórico não encontrado.')
        path=jobs.path(job_id,'output/'+filename)
        if not path.is_file():
            raise HTTPException(404,'Arquivo histórico não encontrado.')
        return FileResponse(path,filename=filename,headers={'X-Export-Compatibility':'unknown'})

    return api
