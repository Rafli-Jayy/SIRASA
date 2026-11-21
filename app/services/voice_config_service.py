"""Admin: pengaturan terpusat, optimistik, audit atomik. Tanpa akses aset client."""
import math
import re
from ..config import load_settings
from ..db import open_connection
from ..repositories import voice_config_repo as repo, admin_repo
from ..utils.permissions import require_role
from . import admin_service as admin


def profile(model, scale, volume, engine="piper", options=None):
    if engine == "pocket":
        return pocket_profile(model, scale, volume, options)
    if engine == "sherpa":
        return sherpa_profile(model, scale, volume, options)
    if engine != "piper" or options not in (None, {}):
        raise admin.AdminValidationError("Engine atau opsi suara tidak valid.")
    if not isinstance(model,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,174}\.onnx',model) or '..' in model:
        raise admin.AdminValidationError('Nama model tidak valid.')
    if isinstance(scale,bool) or isinstance(volume,bool):
        raise admin.AdminValidationError('Kecepatan atau volume tidak valid.')
    try:
        s=float(scale); v=float(volume)
    except (TypeError,ValueError,OverflowError) as exc:
        raise admin.AdminValidationError('Kecepatan atau volume tidak valid.') from exc
    if not math.isfinite(s) or not .5<=s<=2 or not math.isfinite(v) or not 0<=v<=100 or v!=int(v):
        raise admin.AdminValidationError('Length scale 0.5–2.0; volume 0–100%.')
    return model,round(s,3),int(v)


def pocket_profile(model, scale, volume, options):
    from ..utils.pocket_assets import MODEL, VOICES
    if model != MODEL or not isinstance(options,dict) or set(options) != {'voice','threads','eos','tail'}:
        raise admin.AdminValidationError('Profil Pocket tidak valid.')
    voice,threads,eos,tail = (options[k] for k in ('voice','threads','eos','tail'))
    if not isinstance(voice,str) or not (voice in VOICES or re.fullmatch(r'local:[A-Za-z0-9][A-Za-z0-9_.-]{0,100}\.wav',voice) and '..' not in voice):
        raise admin.AdminValidationError('Referensi suara Pocket tidak valid.')
    if type(threads) is not int or not 1<=threads<=8 or type(tail) is not int or not 1<=tail<=16 or type(eos) not in (int,float) or eos not in (-6.,-5.5,-5.,-4.5,-4.):
        raise admin.AdminValidationError('Parameter Pocket tidak valid.')
    _,s,v = profile('validation.onnx',scale,volume)
    if s != 1:
        raise admin.AdminValidationError('Kecepatan Pocket belum dapat diatur.')
    return model,s,v,'pocket',dict(voice=voice,threads=threads,eos=float(eos),tail=tail)


def sherpa_profile(model, scale, volume, options):
    from ..utils.sherpa_assets import MODEL, SPEAKERS
    if model != MODEL or not isinstance(options,dict) or set(options) != {'sid','speed','steps','threads'}:
        raise admin.AdminValidationError('Profil Supertonic tidak valid.')
    sid,speed,steps,threads = (options[k] for k in ('sid','speed','steps','threads'))
    if (type(sid) is not int or sid not in SPEAKERS or type(speed) not in (int,float)
            or not .5<=speed<=2 or type(steps) is not int or not 1<=steps<=16
            or type(threads) is not int or not 1<=threads<=8):
        raise admin.AdminValidationError('Supertonic: speaker 0–9, speed 0.5–2, steps 1–16, thread 1–8.')
    _,s,v = profile('validation.onnx',scale,volume)
    if s != 1:
        raise admin.AdminValidationError('Gunakan parameter speed untuk Supertonic.')
    return model,s,v,'sherpa',dict(sid=sid,speed=round(float(speed),3),steps=steps,threads=threads)


def row_profile(row):
    return profile(row['model_name'],row['length_scale'],row['volume'],row.get('engine_name','piper'),row.get('engine_options'))


def freshness(terminal):
    return bool(terminal and terminal.get('age') is not None and 0<=float(terminal['age'])<=45
                and (terminal.get('voice_runtime') or {}).get('phase') not in (None,'OFFLINE'))


def _check(conn,session):
    admin._authorize(conn,session)
    if not repo.available(conn):
        raise admin.AdminValidationError('Migrasi DEV-023 belum terpasang.')
    if not repo.multi_available(conn):
        raise admin.AdminValidationError('Pasang migrasi DEV-023B-02 untuk menu suara.')


def snapshot(session):
    require_role(session,'ADMIN')
    with open_connection(load_settings()) as conn:
        from ..repositories.loket_repo import readonly_snapshot
        readonly_snapshot(conn)
        _check(conn,session)
        terminal=repo.controller(conn)
        return dict(settings=repo.settings(conn), terminal=terminal, fresh=freshness(terminal), test=repo.latest_test(conn))


def _allowed(conn, candidate):
    terminal=repo.controller(conn)
    runtime=(terminal or {}).get('voice_runtime') or {}
    if not freshness(terminal):
        raise admin.AdminValidationError('Status speaker belum mutakhir. Jalankan launcher pusat suara.')
    engine = candidate[3] if len(candidate)>3 else "piper"
    models = [m for m in runtime.get("models",[]) if m.get("engine","piper")==engine and m["name"]==candidate[0]]
    if engine == 'sherpa' and not repo.sherpa_available(conn):
        raise admin.AdminValidationError('Pasang migrasi DEV-023E untuk Sherpa.')
    if (not models or (engine=="pocket" and candidate[4]["voice"] not in models[0].get("voices",[]))
            or (engine=='sherpa' and candidate[4]['sid'] not in models[0].get('speaker_ids',[]))):
        raise admin.AdminValidationError('Model tidak tersedia pada komputer speaker.')


def save(session, model, scale, volume, expected, engine="piper", options=None):
    require_role(session,'ADMIN'); candidate=profile(model,scale,volume,engine,options)
    with open_connection(load_settings()) as conn:
        _check(conn,session); old=repo.settings(conn,lock=True)
        if not old or old['version']!=expected:
            raise admin.AdminValidationError('Konfigurasi berubah. Buka ulang halaman.')
        _allowed(conn,candidate)
        result=repo.update(conn,candidate,expected,session.user_id)
        if not result: raise admin.AdminValidationError('Konfigurasi berubah. Buka ulang halaman.')
        admin_repo.log_action(conn,session.user_id,'VOICE_SETTINGS_UPDATE','voice_settings',1,
                              f'{row_profile(old)} -> {candidate}; versi {result["version"]}')
        return result['version']


def request_test(session, model, scale, volume, engine="piper", options=None):
    require_role(session,'ADMIN'); candidate=profile(model,scale,volume,engine,options)
    with open_connection(load_settings()) as conn:
        _check(conn,session); _allowed(conn,candidate)
        repo.expire_tests(conn)
        result=repo.add_test(conn,session.user_id,candidate)
        if not result: raise admin.AdminValidationError('Masih ada uji suara yang menunggu atau diproses.')
        admin_repo.log_action(conn,session.user_id,'VOICE_TEST_REQUEST','voice_test_requests',result['id'],'Contoh suara SIRASA')
        return result['id']
