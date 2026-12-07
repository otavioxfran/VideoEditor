"""Análise e geração de relatório em pt-BR a partir de consolidado.json."""
import json
import re
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

from video_editor.core.atomic_io import safe_atomic_write

from .errors import AnalyticsError
from .oauth import default_analytics_dir

DIAS_SEMANA_PT = (
    'Segunda-feira',
    'Terça-feira',
    'Quarta-feira',
    'Quinta-feira',
    'Sexta-feira',
    'Sábado',
    'Domingo',
)


def _faixa_horario(hora):
    if 0 <= hora <= 5:
        return 'Madrugada (00h-05h)'
    if 6 <= hora <= 11:
        return 'Manhã (06h-11h)'
    if 12 <= hora <= 17:
        return 'Tarde (12h-17h)'
    return 'Noite (18h-23h)'


def _parse_published_at(value, tz):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz)


def _fmt_int(value):
    return f'{int(round(value)):,}'.replace(',', '.')


def _fmt_duracao(segundos):
    segundos = int(segundos or 0)
    h, resto = divmod(segundos, 3600)
    m, s = divmod(resto, 60)
    if h:
        return f'{h}h{m:02d}m{s:02d}s'
    return f'{m}m{s:02d}s'


def _normalize_video_for_report(raw, tz):
    analytics = raw.get('analytics') or {}
    totals = raw.get('estatisticas_totais') or {}
    views = int(analytics.get('views') or 0)
    minutes = float(analytics.get('estimatedMinutesWatched') or 0.0)
    avg_dur = float(analytics.get('averageViewDuration') or 0.0)
    avg_pct = float(analytics.get('averageViewPercentage') or 0.0)
    likes = int(analytics.get('likes') or 0)
    comments = int(analytics.get('comments') or 0)
    shares = int(analytics.get('shares') or 0)
    subs = int(analytics.get('subscribersGained') or 0)
    dt = _parse_published_at(raw.get('publicado_em'), tz)

    return {
        'video_id': str(raw.get('video_id') or ''),
        'titulo': str(raw.get('titulo') or '(sem título)'),
        'tipo': 'short' if raw.get('tipo') == 'short' else 'longo',
        'duracao_s': int(raw.get('duracao_s') or 0),
        'publicado_em': str(raw.get('publicado_em') or ''),
        'publicado_local': dt.strftime('%Y-%m-%d %H:%M') if dt else '',
        'dia_semana': DIAS_SEMANA_PT[dt.weekday()] if dt else None,
        'dia_semana_idx': dt.weekday() if dt else None,
        'hora_publicacao': dt.hour if dt else None,
        'faixa_horario': _faixa_horario(dt.hour) if dt else None,
        'views': views,
        'views_totais_canal': int(totals.get('views') or 0),
        'estimatedMinutesWatched': round(minutes, 2),
        'averageViewDuration': round(avg_dur, 2),
        'averageViewPercentage': round(avg_pct, 2),
        'likes': likes,
        'comments': comments,
        'shares': shares,
        'subscribersGained': subs,
    }


def _group_stats(items, total_channel_views):
    count = len(items)
    if count == 0:
        return {
            'quantidade': 0,
            'views_total': 0,
            'views_pct': 0.0,
            'views_media': 0.0,
            'views_mediana': 0.0,
            'retencao_media': 0.0,
            'minutos_assistidos': 0.0,
            'inscritos_ganhos': 0,
            'inscritos_por_1k_views': 0.0,
            'engajamento_pct': 0.0,
        }
    views_list = [v['views'] for v in items]
    views_total = sum(views_list)
    with_views = [v for v in items if v['views'] > 0 and v['averageViewPercentage'] > 0]
    ret_media = (
        sum(v['averageViewPercentage'] for v in with_views) / len(with_views)
        if with_views
        else 0.0
    )
    minutes_total = sum(v['estimatedMinutesWatched'] for v in items)
    subs_total = sum(v['subscribersGained'] for v in items)
    interactions = sum(v['likes'] + v['comments'] + v['shares'] for v in items)

    return {
        'quantidade': count,
        'views_total': views_total,
        'views_pct': round((views_total / total_channel_views * 100) if total_channel_views else 0.0, 1),
        'views_media': round(views_total / count, 1),
        'views_mediana': round(float(statistics.median(views_list)), 1),
        'retencao_media': round(ret_media, 1),
        'minutos_assistidos': round(minutes_total, 1),
        'inscritos_ganhos': subs_total,
        'inscritos_por_1k_views': round((subs_total / views_total * 1000) if views_total else 0.0, 2),
        'engajamento_pct': round((interactions / views_total * 100) if views_total else 0.0, 2),
    }


def _publication_schedule_analysis(videos):
    by_day = {}
    by_slot = {}
    by_hour = {}

    for v in videos:
        if v['dia_semana'] is not None:
            by_day.setdefault(v['dia_semana_idx'], []).append(v)
        if v['faixa_horario'] is not None:
            by_slot.setdefault(v['faixa_horario'], []).append(v)
        if v['hora_publicacao'] is not None:
            by_hour.setdefault(v['hora_publicacao'], []).append(v)

    dias_lista = []
    for idx in sorted(by_day):
        grupo = by_day[idx]
        views_list = [x['views'] for x in grupo]
        with_ret = [x['averageViewPercentage'] for x in grupo if x['views'] > 0 and x['averageViewPercentage'] > 0]
        dias_lista.append({
            'dia': DIAS_SEMANA_PT[idx],
            'quantidade': len(grupo),
            'views_mediana': round(float(statistics.median(views_list)), 1),
            'views_media': round(sum(views_list) / len(grupo), 1),
            'retencao_media': round(sum(with_ret) / len(with_ret), 1) if with_ret else 0.0,
        })

    faixas_lista = []
    for faixa, grupo in by_slot.items():
        views_list = [x['views'] for x in grupo]
        with_ret = [x['averageViewPercentage'] for x in grupo if x['views'] > 0 and x['averageViewPercentage'] > 0]
        faixas_lista.append({
            'faixa': faixa,
            'quantidade': len(grupo),
            'views_mediana': round(float(statistics.median(views_list)), 1),
            'views_media': round(sum(views_list) / len(grupo), 1),
            'retencao_media': round(sum(with_ret) / len(with_ret), 1) if with_ret else 0.0,
        })
    faixas_lista.sort(key=lambda x: (-x['views_mediana'], -x['views_media'], -x['quantidade']))

    faixas_candidatas = [f for f in faixas_lista if f['quantidade'] >= 2] or faixas_lista
    faixas_ranked = sorted(
        faixas_candidatas,
        key=lambda x: (-x['views_mediana'], -x['views_media'], -x['quantidade']),
    )

    horarios_lista = []
    for hora in sorted(by_hour):
        grupo = by_hour[hora]
        views_list = [x['views'] for x in grupo]
        horarios_lista.append({
            'hora': f'{hora:02d}h',
            'quantidade': len(grupo),
            'views_mediana': round(float(statistics.median(views_list)), 1),
            'views_media': round(sum(views_list) / len(grupo), 1),
        })
    horarios_lista.sort(key=lambda x: (-x['views_mediana'], -x['views_media'], -x['quantidade']))
    horarios_candidatos = [h for h in horarios_lista if h['quantidade'] >= 2] or horarios_lista

    dias_candidatos = [d for d in dias_lista if d['quantidade'] >= 2] or dias_lista
    dias_ranked = sorted(
        dias_candidatos,
        key=lambda x: (-x['views_mediana'], -x['views_media'], -x['quantidade']),
    )
    melhor_dia = dias_ranked[0] if dias_ranked else None
    melhor_faixa = faixas_ranked[0] if faixas_ranked else None
    melhor_hora = horarios_candidatos[0] if horarios_candidatos else None

    return {
        'melhor_dia': melhor_dia,
        'melhor_faixa': melhor_faixa,
        'melhor_hora': melhor_hora,
        'por_dia_semana': dias_lista,
        'por_faixa_horario': faixas_lista,
        'por_hora': horarios_lista,
    }


def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _gerar_conclusoes(videos, shorts_stats, longos_stats, schedule, mediana_views, total_views):
    """Deriva até 3 conclusões estritamente sustentadas pelos números coletados."""
    if not videos:
        return ['Nenhum vídeo disponível no consolidado para extrair conclusões.']

    candidatos = []

    # 1. Gancho em pergunta ('?') — prioriza Shorts, depois geral
    shorts_valid = [v for v in videos if v['tipo'] == 'short' and v['views'] > 0 and v['averageViewPercentage'] > 0]
    shorts_q = [v for v in shorts_valid if '?' in v['titulo']]
    shorts_no_q = [v for v in shorts_valid if '?' not in v['titulo']]
    if len(shorts_q) >= 2 and len(shorts_no_q) >= 2:
        r_q = _mean([v['averageViewPercentage'] for v in shorts_q])
        r_nq = _mean([v['averageViewPercentage'] for v in shorts_no_q])
        if r_nq > 0 and r_q > r_nq and (r_q - r_nq) >= 1.0:
            diff_pct = (r_q - r_nq) / r_nq * 100
            candidatos.append((
                100.0 + diff_pct,
                'pergunta_shorts',
                f"Os Shorts com gancho em pergunta ('?') retêm {diff_pct:.1f}% a mais em média "
                f"({r_q:.1f}% vs {r_nq:.1f}%, n={len(shorts_q)} vs {len(shorts_no_q)}).",
            ))
        elif r_q > 0 and r_nq > r_q and (r_nq - r_q) >= 1.0:
            diff_pct = (r_nq - r_q) / r_q * 100
            candidatos.append((
                100.0 + diff_pct,
                'pergunta_shorts',
                f"Os Shorts sem pergunta no título retêm {diff_pct:.1f}% a mais em média "
                f"({r_nq:.1f}% vs {r_q:.1f}%, n={len(shorts_no_q)} vs {len(shorts_q)}).",
            ))
    else:
        valid_all = [v for v in videos if v['views'] > 0 and v['averageViewPercentage'] > 0]
        all_q = [v for v in valid_all if '?' in v['titulo']]
        all_nq = [v for v in valid_all if '?' not in v['titulo']]
        if len(all_q) >= 2 and len(all_nq) >= 2:
            r_q = _mean([v['averageViewPercentage'] for v in all_q])
            r_nq = _mean([v['averageViewPercentage'] for v in all_nq])
            if r_nq > 0 and abs(r_q - r_nq) >= 1.0:
                if r_q > r_nq:
                    diff_pct = (r_q - r_nq) / r_nq * 100
                    candidatos.append((
                        90.0 + diff_pct,
                        'pergunta_geral',
                        f"Vídeos com pergunta ('?') no título retêm {diff_pct:.1f}% a mais em média "
                        f"({r_q:.1f}% vs {r_nq:.1f}%, n={len(all_q)} vs {len(all_nq)}).",
                    ))
                else:
                    diff_pct = (r_nq - r_q) / r_q * 100
                    candidatos.append((
                        90.0 + diff_pct,
                        'pergunta_geral',
                        f"Vídeos sem pergunta no título retêm {diff_pct:.1f}% a mais em média "
                        f"({r_nq:.1f}% vs {r_q:.1f}%, n={len(all_nq)} vs {len(all_q)}).",
                    ))

    # 2. Shorts x Longos: conversão de inscritos por 1k views ou alcance mediano
    if shorts_stats['quantidade'] >= 2 and longos_stats['quantidade'] >= 2:
        l_sub = longos_stats['inscritos_por_1k_views']
        s_sub = shorts_stats['inscritos_por_1k_views']
        if s_sub > 0 and l_sub >= s_sub * 1.25:
            ratio = l_sub / s_sub
            candidatos.append((
                85.0 + ratio * 5,
                'shorts_vs_longos',
                f"Vídeos longos convertem {ratio:.1f}x mais inscritos por 1.000 views que Shorts "
                f"({l_sub:.2f} vs {s_sub:.2f}; {longos_stats['inscritos_ganhos']} vs {shorts_stats['inscritos_ganhos']} inscritos).",
            ))
        elif l_sub > 0 and s_sub >= l_sub * 1.25:
            ratio = s_sub / l_sub
            candidatos.append((
                85.0 + ratio * 5,
                'shorts_vs_longos',
                f"Shorts convertem {ratio:.1f}x mais inscritos por 1.000 views que longos "
                f"({s_sub:.2f} vs {l_sub:.2f}; {shorts_stats['inscritos_ganhos']} vs {longos_stats['inscritos_ganhos']} inscritos).",
            ))
        elif shorts_stats['views_mediana'] > 0 and longos_stats['views_mediana'] > 0:
            s_med = shorts_stats['views_mediana']
            l_med = longos_stats['views_mediana']
            if s_med >= l_med * 1.15:
                pct = (s_med - l_med) / l_med * 100
                candidatos.append((
                    80.0 + min(pct, 100),
                    'shorts_vs_longos',
                    f"Shorts têm mediana de views {pct:.1f}% maior que longos "
                    f"({_fmt_int(s_med)} vs {_fmt_int(l_med)}, n={shorts_stats['quantidade']} vs {longos_stats['quantidade']}).",
                ))
            elif l_med >= s_med * 1.15:
                pct = (l_med - s_med) / s_med * 100
                candidatos.append((
                    80.0 + min(pct, 100),
                    'shorts_vs_longos',
                    f"Vídeos longos têm mediana de views {pct:.1f}% maior que Shorts "
                    f"({_fmt_int(l_med)} vs {_fmt_int(s_med)}, n={longos_stats['quantidade']} vs {shorts_stats['quantidade']}).",
                ))

    # 3. Melhor dia da semana / faixa de horário (com amostra >= 2)
    dias_multi = [d for d in schedule['por_dia_semana'] if d['quantidade'] >= 2]
    if dias_multi and mediana_views > 0:
        melhor = max(dias_multi, key=lambda d: (d['views_mediana'], d['views_media']))
        if melhor['views_mediana'] > mediana_views * 1.10:
            pct = (melhor['views_mediana'] - mediana_views) / mediana_views * 100
            candidatos.append((
                75.0 + min(pct, 80),
                'melhor_dia',
                f"Publicações em {melhor['dia']} alcançam mediana de {_fmt_int(melhor['views_mediana'])} views — "
                f"{pct:.1f}% acima da mediana do canal ({_fmt_int(mediana_views)}, n={melhor['quantidade']}).",
            ))
    elif schedule['por_faixa_horario'] and mediana_views > 0:
        faixas_multi = [f for f in schedule['por_faixa_horario'] if f['quantidade'] >= 2]
        if faixas_multi:
            melhor_f = max(faixas_multi, key=lambda f: (f['views_mediana'], f['views_media']))
            if melhor_f['views_mediana'] > mediana_views * 1.10:
                pct = (melhor_f['views_mediana'] - mediana_views) / mediana_views * 100
                candidatos.append((
                    70.0 + min(pct, 80),
                    'melhor_faixa',
                    f"Publicações na faixa {melhor_f['faixa']} atingem mediana de {_fmt_int(melhor_f['views_mediana'])} views — "
                    f"{pct:.1f}% acima da mediana do canal (n={melhor_f['quantidade']}).",
                ))

    # 4. Números no título
    com_num = [v for v in videos if re.search(r'\d', v['titulo'])]
    sem_num = [v for v in videos if not re.search(r'\d', v['titulo'])]
    if len(com_num) >= 2 and len(sem_num) >= 2:
        med_c = float(statistics.median([v['views'] for v in com_num]))
        med_s = float(statistics.median([v['views'] for v in sem_num]))
        if med_s > 0 and med_c >= med_s * 1.15:
            pct = (med_c - med_s) / med_s * 100
            candidatos.append((
                65.0 + min(pct, 60),
                'numeros_titulo',
                f"Vídeos com números no título registram mediana de {_fmt_int(med_c)} views contra "
                f"{_fmt_int(med_s)} dos demais (+{pct:.1f}%, n={len(com_num)} vs {len(sem_num)}).",
            ))

    # 5. Retenção acima da mediana vs views
    valid_ret = [v for v in videos if v['views'] > 0 and v['averageViewPercentage'] > 0]
    if len(valid_ret) >= 4:
        med_ret = float(statistics.median([v['averageViewPercentage'] for v in valid_ret]))
        acima_ret = [v for v in valid_ret if v['averageViewPercentage'] >= med_ret]
        abaixo_ret = [v for v in valid_ret if v['averageViewPercentage'] < med_ret]
        if len(acima_ret) >= 2 and len(abaixo_ret) >= 2:
            med_v_hi = float(statistics.median([v['views'] for v in acima_ret]))
            med_v_lo = float(statistics.median([v['views'] for v in abaixo_ret]))
            if med_v_lo > 0 and med_v_hi >= med_v_lo * 1.15:
                pct = (med_v_hi - med_v_lo) / med_v_lo * 100
                candidatos.append((
                    60.0 + min(pct, 60),
                    'retencao_views',
                    f"Vídeos com retenção >= {med_ret:.1f}% têm mediana de {_fmt_int(med_v_hi)} views vs "
                    f"{_fmt_int(med_v_lo)} abaixo dessa marca (+{pct:.1f}%, n={len(acima_ret)} vs {len(abaixo_ret)}).",
                ))

    # 6. Concentração de audiência (Pareto)
    if len(videos) >= 3 and total_views > 0:
        ranked = sorted(videos, key=lambda v: (-v['views'], v['titulo']))
        top_k = max(1, round(len(videos) * 0.2))
        top_views = sum(v['views'] for v in ranked[:top_k])
        share = top_views / total_views * 100
        top_pct = top_k / len(videos) * 100
        candidatos.append((
            50.0 + share * 0.3,
            'concentracao',
            f"Os {top_k} vídeo(s) mais vistos ({top_pct:.0f}% dos {len(videos)} analisados) "
            f"concentram {share:.1f}% das views do período ({_fmt_int(top_views)} de {_fmt_int(total_views)}).",
        ))

    candidatos.sort(key=lambda item: -item[0])
    escolhidas = []
    tipos_usados = set()
    for _, kind, texto in candidatos:
        if kind in tipos_usados:
            continue
        tipos_usados.add(kind)
        escolhidas.append(texto)
        if len(escolhidas) == 3:
            break

    # Se a amostra for muito pequena (ex.: 1-2 vídeos), completa apenas com fatos diretos sem inventar
    if len(escolhidas) < 3 and videos:
        ranked = sorted(videos, key=lambda v: (-v['views'], v['titulo']))
        top = ranked[0]
        if len(escolhidas) < 3 and total_views > 0:
            share_top = top['views'] / total_views * 100
            fato = (
                f"O vídeo líder no período (\"{top['titulo']}\") responde por {share_top:.1f}% "
                f"das views ({_fmt_int(top['views'])} de {_fmt_int(total_views)})."
            )
            if fato not in escolhidas:
                escolhidas.append(fato)
        if len(escolhidas) < 3:
            total_subs = sum(v['subscribersGained'] for v in videos)
            total_min = sum(v['estimatedMinutesWatched'] for v in videos)
            escolhidas.append(
                f"No conjunto analisado ({len(videos)} vídeo(s)), foram somados "
                f"{_fmt_int(total_min)} minutos assistidos e {_fmt_int(total_subs)} novos inscritos."
            )
        if len(escolhidas) < 3:
            escolhidas.append(
                f"A mediana do canal no período é de {_fmt_int(mediana_views)} views por vídeo "
                f"(amostra pequena: {len(videos)} vídeo(s))."
            )

    return escolhidas[:3]


def analisar_consolidado(consolidado, tz_offset_hours=-3):
    """Calcula rankings, comparações, melhor horário, mediana e conclusões objetivas."""
    if not isinstance(consolidado, dict) or 'videos' not in consolidado:
        raise AnalyticsError('Arquivo consolidado.json inválido ou incompleto.')

    tz = timezone(timedelta(hours=int(tz_offset_hours)))
    raw_videos = consolidado.get('videos') or {}
    if isinstance(raw_videos, dict):
        items = list(raw_videos.values())
    elif isinstance(raw_videos, list):
        items = list(raw_videos)
    else:
        items = []

    videos = [_normalize_video_for_report(v, tz) for v in items]
    total_views = sum(v['views'] for v in videos)
    mediana_views = round(float(statistics.median([v['views'] for v in videos])), 1) if videos else 0.0

    ranking_views = sorted(
        videos,
        key=lambda v: (-v['views'], -v['averageViewPercentage'], v['titulo']),
    )
    ranking_retencao = sorted(
        [v for v in videos if v['views'] > 0 and v['averageViewPercentage'] > 0],
        key=lambda v: (-v['averageViewPercentage'], -v['views'], v['titulo']),
    )

    shorts = [v for v in videos if v['tipo'] == 'short']
    longos = [v for v in videos if v['tipo'] == 'longo']
    shorts_stats = _group_stats(shorts, total_views)
    longos_stats = _group_stats(longos, total_views)

    schedule = _publication_schedule_analysis(videos)

    acima_mediana = []
    abaixo_mediana = []
    for v in ranking_views:
        delta_pct = (
            round((v['views'] - mediana_views) / mediana_views * 100, 1)
            if mediana_views > 0
            else 0.0
        )
        entry = {
            'video_id': v['video_id'],
            'titulo': v['titulo'],
            'tipo': v['tipo'],
            'views': v['views'],
            'retencao_pct': v['averageViewPercentage'],
            'delta_mediana_pct': delta_pct,
        }
        if v['views'] > mediana_views:
            acima_mediana.append(entry)
        else:
            abaixo_mediana.append(entry)

    conclusoes = _gerar_conclusoes(
        videos, shorts_stats, longos_stats, schedule, mediana_views, total_views
    )

    return {
        'canal': consolidado.get('canal') or {},
        'periodo': consolidado.get('periodo_mais_recente') or {},
        'atualizado_em': consolidado.get('atualizado_em') or '',
        'fuso_horario': f'UTC{int(tz_offset_hours):+d}',
        'resumo': {
            'total_videos': len(videos),
            'total_shorts': len(shorts),
            'total_longos': len(longos),
            'views_totais_periodo': total_views,
            'minutos_assistidos_totais': round(sum(v['estimatedMinutesWatched'] for v in videos), 1),
            'inscritos_ganhos_totais': sum(v['subscribersGained'] for v in videos),
            'mediana_views': mediana_views,
        },
        'ranking_views': ranking_views,
        'ranking_retencao': ranking_retencao,
        'shorts_vs_longos': {
            'shorts': shorts_stats,
            'longos': longos_stats,
        },
        'melhor_publicacao': schedule,
        'mediana_canal': {
            'mediana_views': mediana_views,
            'acima': acima_mediana,
            'abaixo_ou_igual': abaixo_mediana,
        },
        'conclusoes': conclusoes,
    }


def render_markdown(analise):
    """Formata a análise completa em Markdown pt-BR."""
    canal = analise.get('canal') or {}
    periodo = analise.get('periodo') or {}
    resumo = analise['resumo']
    svl = analise['shorts_vs_longos']
    sched = analise['melhor_publicacao']
    med = analise['mediana_canal']

    lines = [
        f"# Relatório de Analytics — {canal.get('titulo') or 'Canal do YouTube'}",
        '',
        f"- **Período analisado:** {periodo.get('start_date') or '?'} a {periodo.get('end_date') or '?'} "
        f"({periodo.get('dias') or '?'} dias)",
        f"- **Vídeos analisados:** {resumo['total_videos']} "
        f"({resumo['total_shorts']} Shorts, {resumo['total_longos']} longos)",
        f"- **Views no período:** {_fmt_int(resumo['views_totais_periodo'])} | "
        f"**Minutos assistidos:** {_fmt_int(resumo['minutos_assistidos_totais'])} | "
        f"**Inscritos ganhos:** {_fmt_int(resumo['inscritos_ganhos_totais'])}",
        f"- **Mediana do canal:** {_fmt_int(resumo['mediana_views'])} views/vídeo",
        '',
        '## 3 Conclusões Objetivas',
        '',
    ]
    for idx, conc in enumerate(analise['conclusoes'], 1):
        lines.append(f'{idx}. {conc}')

    lines.extend(['', '## Shorts x Vídeos Longos', ''])
    lines.append('| Métrica | Shorts | Longos |')
    lines.append('| --- | ---: | ---: |')
    s, lo = svl['shorts'], svl['longos']
    lines.append(f"| Quantidade | {s['quantidade']} | {lo['quantidade']} |")
    lines.append(f"| Views totais | {_fmt_int(s['views_total'])} ({s['views_pct']:.1f}%) | {_fmt_int(lo['views_total'])} ({lo['views_pct']:.1f}%) |")
    lines.append(f"| Mediana de views | {_fmt_int(s['views_mediana'])} | {_fmt_int(lo['views_mediana'])} |")
    lines.append(f"| Média de views | {_fmt_int(s['views_media'])} | {_fmt_int(lo['views_media'])} |")
    lines.append(f"| Retenção média | {s['retencao_media']:.1f}% | {lo['retencao_media']:.1f}% |")
    lines.append(f"| Minutos assistidos | {_fmt_int(s['minutos_assistidos'])} | {_fmt_int(lo['minutos_assistidos'])} |")
    lines.append(f"| Inscritos ganhos | {_fmt_int(s['inscritos_ganhos'])} | {_fmt_int(lo['inscritos_ganhos'])} |")
    lines.append(f"| Inscritos / 1.000 views | {s['inscritos_por_1k_views']:.2f} | {lo['inscritos_por_1k_views']:.2f} |")
    lines.append(f"| Engajamento | {s['engajamento_pct']:.2f}% | {lo['engajamento_pct']:.2f}% |")

    lines.extend(['', '## Ranking por Views', ''])
    if analise['ranking_views']:
        lines.append('| # | Título | Tipo | Views | Retenção | Duração média | Inscritos | Publicação |')
        lines.append('| ---: | --- | --- | ---: | ---: | ---: | ---: | --- |')
        for idx, v in enumerate(analise['ranking_views'], 1):
            lines.append(
                f"| {idx} | {v['titulo']} | {v['tipo']} | {_fmt_int(v['views'])} | "
                f"{v['averageViewPercentage']:.1f}% | {_fmt_duracao(v['averageViewDuration'])} | "
                f"{v['subscribersGained']} | {v['publicado_local'] or '-'} |"
            )
    else:
        lines.append('Nenhum vídeo registrado.')

    lines.extend(['', '## Ranking por Retenção Média', ''])
    if analise['ranking_retencao']:
        lines.append('| # | Título | Tipo | Retenção | Views | Duração |')
        lines.append('| ---: | --- | --- | ---: | ---: | ---: |')
        for idx, v in enumerate(analise['ranking_retencao'], 1):
            lines.append(
                f"| {idx} | {v['titulo']} | {v['tipo']} | {v['averageViewPercentage']:.1f}% | "
                f"{_fmt_int(v['views'])} | {_fmt_duracao(v['duracao_s'])} |"
            )
    else:
        lines.append('Sem dados de retenção disponíveis.')

    lines.extend([
        '',
        f"## Melhor Dia e Horário de Publicação ({analise['fuso_horario']})",
        '',
    ])
    if sched['melhor_dia']:
        md = sched['melhor_dia']
        lines.append(
            f"- **Melhor dia da semana:** {md['dia']} "
            f"(mediana de {_fmt_int(md['views_mediana'])} views, n={md['quantidade']})"
        )
    if sched['melhor_faixa']:
        mf = sched['melhor_faixa']
        lines.append(
            f"- **Melhor faixa de horário:** {mf['faixa']} "
            f"(mediana de {_fmt_int(mf['views_mediana'])} views, n={mf['quantidade']})"
        )
    if sched['melhor_hora']:
        mh = sched['melhor_hora']
        lines.append(
            f"- **Melhor horário pontual:** {mh['hora']} "
            f"(mediana de {_fmt_int(mh['views_mediana'])} views, n={mh['quantidade']})"
        )
    if sched['por_dia_semana']:
        lines.extend(['', '| Dia | Vídeos | Mediana views | Média views | Retenção média |', '| --- | ---: | ---: | ---: | ---: |'])
        for d in sched['por_dia_semana']:
            lines.append(
                f"| {d['dia']} | {d['quantidade']} | {_fmt_int(d['views_mediana'])} | "
                f"{_fmt_int(d['views_media'])} | {d['retencao_media']:.1f}% |"
            )

    lines.extend([
        '',
        f"## Acima e Abaixo da Mediana do Canal ({_fmt_int(med['mediana_views'])} views)",
        '',
        '### Acima da mediana',
        '',
    ])
    if med['acima']:
        for v in med['acima']:
            lines.append(
                f"- **{v['titulo']}** ({v['tipo']}): {_fmt_int(v['views'])} views "
                f"(+{v['delta_mediana_pct']:.1f}% vs mediana, retenção {v['retencao_pct']:.1f}%)"
            )
    else:
        lines.append('- Nenhum vídeo acima da mediana.')

    lines.extend(['', '### Abaixo ou na mediana', ''])
    if med['abaixo_ou_igual']:
        for v in med['abaixo_ou_igual']:
            sinal = '+' if v['delta_mediana_pct'] > 0 else ''
            lines.append(
                f"- **{v['titulo']}** ({v['tipo']}): {_fmt_int(v['views'])} views "
                f"({sinal}{v['delta_mediana_pct']:.1f}% vs mediana, retenção {v['retencao_pct']:.1f}%)"
            )
    else:
        lines.append('- Nenhum vídeo abaixo da mediana.')

    lines.append('')
    return '\n'.join(lines)


def gerar_relatorio(
    analytics_dir=None,
    formato='md',
    today_fn=None,
    tz_offset_hours=-3,
):
    """Lê consolidado.json, gera análise, grava relatorio-<data>.md e retorna resultado."""
    base_dir = Path(analytics_dir) if analytics_dir is not None else default_analytics_dir()
    consolidado_path = base_dir / 'consolidado.json'
    if not consolidado_path.is_file():
        raise AnalyticsError(
            f'Nenhuma coleta encontrada em {consolidado_path}. '
            'Execute primeiro: python cli.py analytics coletar'
        )
    try:
        consolidado = json.loads(consolidado_path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise AnalyticsError(f'Não foi possível ler {consolidado_path}: {exc}') from exc

    analise = analisar_consolidado(consolidado, tz_offset_hours=tz_offset_hours)
    markdown = render_markdown(analise)

    hoje = (today_fn or (lambda: datetime.now().date().isoformat()))()
    md_path = base_dir / f'relatorio-{hoje}.md'
    safe_atomic_write(md_path, markdown, encoding='utf-8', description='relatório YouTube Analytics')

    analise['arquivo_relatorio'] = str(md_path)
    return {
        'formato': formato,
        'arquivo_relatorio': str(md_path),
        'markdown': markdown,
        'analise': analise,
    }
