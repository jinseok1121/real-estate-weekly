"""Collect complete MOLIT pages, calculate weekly statistics, and render reports."""
from __future__ import annotations
import argparse
import asyncio
from bisect import bisect_left, bisect_right
import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import html
import json
import logging
import math
import os
from pathlib import Path
import statistics
import sys
from urllib.parse import unquote

import httpx
from defusedxml.ElementTree import fromstring
from dotenv import dotenv_values

KST = timezone(timedelta(hours=9))
DEFAULT_WORKSPACE = Path(os.environ.get('REAL_ESTATE_WEEKLY_WORKSPACE', Path.cwd()))
SKILL = Path(__file__).resolve().parents[1]
DISTRICTS = dict(zip(
    ['11110','11140','11170','11200','11215','11230','11260','11290','11305','11320','11350','11380','11410','11440','11470','11500','11530','11545','11560','11590','11620','11650','11680','11710','11740'],
    ['종로구','중구','용산구','성동구','광진구','동대문구','중랑구','성북구','강북구','도봉구','노원구','은평구','서대문구','마포구','양천구','강서구','구로구','금천구','영등포구','동작구','관악구','서초구','강남구','송파구','강동구']))
ENDPOINTS = {
    'trade':'https://apis.data.go.kr/1613000/RTMSDataSvcAptTrade/getRTMSDataSvcAptTrade',
    'rent':'https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent'}
SOURCES = {'매매':'https://www.data.go.kr/data/15126469/openapi.do',
           '전월세':'https://www.data.go.kr/data/15126474/openapi.do'}
METRICS = {'sale':'매매', 'jeonse':'전세', 'rent':'월세(환산임대료)'}

def save(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')

def month_shift(day, delta):
    y, m = divmod(day.year * 12 + day.month - 1 + delta, 12)
    return date(y, m + 1, 1)

def report_period(day=None):
    day = date.fromisoformat(day) if isinstance(day, str) else day or datetime.now(KST).date()
    monday = day - timedelta(days=day.weekday())
    return monday, monday - timedelta(days=1)

def needed_months(end):
    first = min(end - timedelta(weeks=51, days=34), month_shift(end, -3))
    cursor = first.replace(day=1); months = []
    while cursor <= end:
        months.append(cursor.strftime('%Y%m')); cursor = month_shift(cursor, 1)
    return months

def txt(item, tag):
    return (item.findtext(tag) or '').strip()

def number(value):
    result = float(value.replace(',', '').strip())
    if not math.isfinite(result): raise ValueError('Nonfinite amount')
    return result

def normalize(item, kind, code):
    if txt(item, 'cdealType').upper() == 'O' or txt(item, 'cdealDay'):
        return None, 'cancelled'
    try:
        day = date(int(txt(item,'dealYear')), int(txt(item,'dealMonth')), int(txt(item,'dealDay')))
        area = number(txt(item,'excluUseAr'))
        if area <= 0: raise ValueError('Area')
        base = dict(code=code, date=day.isoformat(), area=area, apartment=txt(item,'aptNm'),
                    dong=txt(item,'umdNm'), contract_type=txt(item,'contractType'))
        if kind == 'trade':
            amount = number(txt(item,'dealAmount'))
            if amount <= 0: raise ValueError('Price')
            base.update(metric='sale', value=amount/area)
        else:
            deposit = number(txt(item,'deposit')); rent = number(txt(item,'monthlyRent'))
            if deposit < 0 or rent < 0 or deposit + rent <= 0: raise ValueError('Rent')
            base.update(metric='jeonse' if rent == 0 else 'rent',
                        value=deposit/area if rent == 0 else (rent+deposit*.04/12)/area)
        return base, None
    except (ValueError, TypeError):
        return None, 'invalid'

class Collector:
    def __init__(self, workspace, key, max_requests=1200, page_size=1000, concurrency=2):
        self.workspace=Path(workspace); self.key=unquote(key.strip()); self.limit=max_requests
        self.count=0; self.page_size=page_size; self.abort=False; self.concurrency=concurrency

    async def request(self, client, kind, code, month, page):
        for attempt in range(3):
            if self.abort or self.count >= self.limit:
                raise RuntimeError('API 요청 상한 또는 인증·할당량 오류로 중단')
            self.count += 1
            try:
                response = await client.get(ENDPOINTS[kind], params=dict(serviceKey=self.key,
                    LAWD_CD=code, DEAL_YMD=month, pageNo=page, numOfRows=self.page_size))
                if response.status_code in (401,403):
                    self.abort=True; raise RuntimeError('API 인증·접근 권한 확인 필요')
                response.raise_for_status()
                root = fromstring(response.text)
                status = root.findtext('.//resultCode') or root.findtext('.//returnReasonCode') or ''
                if status not in ('000','00','0','03'):
                    if status in ('20','22','30','31','SERVICE_KEY_IS_NOT_REGISTERED_ERROR'): self.abort=True
                    raise RuntimeError('API 오류 코드 '+status[:80])
                return root, response.text
            except (httpx.HTTPError, TimeoutError) as exc:
                if attempt == 2:
                    status=exc.response.status_code if isinstance(exc,httpx.HTTPStatusError) else type(exc).__name__
                    raise RuntimeError('API 네트워크·HTTP 응답 오류: '+str(status)) from None
                await asyncio.sleep(2*(attempt+1))
        raise RuntimeError('API 응답 실패')

    async def fetch_month(self, client, kind, code, month):
        page=1; raw_count=0; records=[]; cancelled=invalid=0; total=None; hashes=[]
        while total is None or raw_count < total:
            root, raw = await self.request(client, kind, code, month, page)
            current_total=int(root.findtext('.//totalCount') or 0)
            if total is not None and total != current_total:
                raise RuntimeError('페이지 수집 중 totalCount 변경: 재수집 필요')
            total=current_total; items=root.findall('.//item')
            if not items and raw_count < total: raise RuntimeError('중간 페이지 누락')
            raw_count += len(items)
            if raw_count > total: raise RuntimeError('원문 건수가 totalCount 초과')
            for item in items:
                record, excluded=normalize(item,kind,code)
                if excluded == 'cancelled': cancelled+=1
                elif excluded: invalid+=1
                else: records.append(record)
            raw_hash=hashlib.sha256(raw.encode()).hexdigest()
            raw_path=self.workspace/'real-estate-weekly/cache/raw'/f'{kind}_{code}_{month}_{page}_{raw_hash[:12]}.xml'
            raw_path.parent.mkdir(parents=True,exist_ok=True); raw_path.write_text(raw,encoding='utf-8')
            hashes.append(raw_hash); page+=1
            if page > 100: raise RuntimeError('페이지 상한 초과')
        return dict(kind=kind,code=code,month=month,total_count=total,raw_count=raw_count,
                    cancelled=cancelled,invalid=invalid,records=records,pages=page-1,
                    page_sha256=hashes,fetched_at=datetime.now(KST).isoformat())

    async def collect(self, day=None, codes=None, months=None):
        monday,end=report_period(day); all_months=needed_months(end)
        chosen_months=months or all_months; chosen_codes=codes or list(DISTRICTS)
        tasks=[(kind,code,month) for kind in ENDPOINTS for code in chosen_codes for month in chosen_months]
        semaphore=asyncio.Semaphore(self.concurrency); errors=[]; sources=[]; records=[]; completed=0
        async with httpx.AsyncClient(timeout=25) as client:
            async def job(kind,code,month):
                nonlocal completed
                async with semaphore:
                    cache=self.workspace/'real-estate-weekly/cache'/f'{kind}_{code}_{month}.json'
                    try:
                        cached=json.loads(cache.read_text(encoding='utf-8')) if cache.exists() else None
                        age=(datetime.now(KST)-datetime.fromisoformat(cached['fetched_at'])).total_seconds() if cached else math.inf
                        max_age=6*3600 if month >= month_shift(end,-3).strftime('%Y%m') else 30*86400
                        if not cached or age > max_age or cached['raw_count'] != cached['total_count']:
                            cached=await self.fetch_month(client,kind,code,month); save(cache,cached)
                        records.extend(cached['records'])
                        sources.append({k:v for k,v in cached.items() if k!='records'})
                    except Exception as exc:
                        message=str(exc).replace(self.key,'***')
                        errors.append(dict(kind=kind,code=code,month=month,error=message[:200]))
                    completed+=1
                    if completed%50==0:
                        print(json.dumps(dict(progress=completed,total=len(tasks),requests=self.count,errors=len(errors))),flush=True)
            await asyncio.gather(*(job(*task) for task in tasks))
        scope_complete=(set(chosen_codes)==set(DISTRICTS) and set(chosen_months)==set(all_months))
        return dict(schema='real-estate-weekly/1',report_date=monday.isoformat(),week_end=end.isoformat(),
                    extracted_at=datetime.now(KST).isoformat(),months=all_months,
                    districts=DISTRICTS,window_weeks=4,min_n=20,rent_conversion=.04,
                    complete=scope_complete and not errors and len(sources)==len(tasks),
                    errors=errors,sources=sources,request_count=self.count,records=records,
                    synthetic=False)

def pct(current, previous):
    return (current/previous-1)*100 if current is not None and previous is not None and previous>0 else None

def analyze(dataset):
    end=date.fromisoformat(dataset['week_end']); min_n=dataset['min_n']; weeks=dataset['window_weeks']
    month_dates=[month_shift(end,i) for i in (-2,-1,0)]
    ends=[end-timedelta(weeks=i) for i in reversed(range(52))]
    groups={}
    for code,name in DISTRICTS.items():
        group={'name':name,'metrics':{}}
        for metric in METRICS:
            rows=sorted((r for r in dataset['records'] if r['code']==code and r['metric']==metric),key=lambda r:r['date'])
            dates=[r['date'] for r in rows]
            def med(start,stop):
                a=bisect_left(dates,start.isoformat()); b=bisect_right(dates,stop.isoformat())
                selected=rows[a:b]; count=len(selected)
                return (statistics.median(r['value'] for r in selected) if count>=min_n else None),count
            series=[]
            for stop in ends:
                value,count=med(stop-timedelta(days=weeks*7-1),stop)
                prior,prior_n=med(stop-timedelta(days=weeks*7+6),stop-timedelta(days=7))
                _,week_n=med(stop-timedelta(days=6),stop)
                series.append(dict(end=stop.isoformat(),value=value,n=count,prior_n=prior_n,week_n=week_n,rate=pct(value,prior)))
            base=next((p['value'] for p in series if p['value'] is not None),None)
            for p in series: p['index']=p['value']/base*100 if p['value'] is not None and base else None
            monthly=[]
            for start in month_dates:
                stop=min(date(start.year,start.month,calendar.monthrange(start.year,start.month)[1]),end)
                prior_start=month_shift(start,-1)
                partial=stop.day < calendar.monthrange(start.year,start.month)[1]
                prior_stop=date(prior_start.year,prior_start.month,
                    min(stop.day,calendar.monthrange(prior_start.year,prior_start.month)[1]) if partial else calendar.monthrange(prior_start.year,prior_start.month)[1])
                value,count=med(start,stop); previous,previous_n=med(prior_start,prior_stop)
                monthly.append(dict(label=start.strftime('%Y-%m'),partial=partial,rate=pct(value,previous),n=count,prior_n=previous_n))
            group['metrics'][metric]=dict(latest=series[-1],series=series,monthly=monthly)
        groups[code]=group
    rankings={}
    for metric in METRICS:
        valid=[dict(code=c,name=g['name'],**g['metrics'][metric]['latest']) for c,g in groups.items() if g['metrics'][metric]['latest']['rate'] is not None]
        rankings[metric]={'up':sorted([r for r in valid if r['rate']>0],key=lambda r:(-r['rate'],r['name']))[:5],
                          'down':sorted([r for r in valid if r['rate']<0],key=lambda r:(r['rate'],r['name']))[:5],
                          'eligible':len(valid)}
    return dict(report_date=dataset['report_date'],week_start=(end-timedelta(days=6)).isoformat(),week_end=end.isoformat(),
                extracted_at=dataset['extracted_at'],months=[d.strftime('%Y-%m') for d in month_dates],
                groups=groups,rankings=rankings,complete=dataset['complete'],synthetic=dataset.get('synthetic',False),
                errors=dataset['errors'],source_count=len(dataset['sources']),window_weeks=weeks,min_n=min_n)

def validate_analysis(analysis):
    if len(analysis['groups']) != 25: raise ValueError('25개 구가 아님')
    if len(analysis['months']) != 3: raise ValueError('3개월이 아님')
    for group in analysis['groups'].values():
        for metric in METRICS:
            value=group['metrics'][metric]
            if len(value['series']) != 52: raise ValueError('52주가 아님')
            for point in value['series']:
                if point['rate'] is not None and (point['n']<20 or point['prior_n']<20):
                    raise ValueError('최소 표본 위반')
    for metric in METRICS:
        for side,sign in [('up',1),('down',-1)]:
            rows=analysis['rankings'][metric][side]
            if len(rows)>5 or any(row['rate']*sign<=0 for row in rows): raise ValueError('순위 방향 위반')

def fmt(value, signed=False):
    if value is None: return 'N/A'
    return (f'{value:+.2f}' if signed else f'{value:,.2f}').replace('-', '−')

def default_notes(a):
    summaries={}
    for metric,label in METRICS.items():
        rank=a['rankings'][metric]; valid=rank['eligible']
        summaries[metric+'-main']=[f'{label}의 주간 변화율을 비교할 수 있는 구는 {valid}개이다.',
            f'나머지 {25-valid}개 구는 비교 창의 표본 부족 등으로 N/A이다.',
            '전략기획팀은 최근 신고 건수와 거래 구성을 확인한 뒤 지역별 변화를 해석해야 한다.']
        for side,word in [('up','상승'),('down','하락')]:
            rows=rank[side]
            first=f"{rows[0]['name']}의 4주 중앙값 전주비는 {fmt(rows[0]['rate'],True)}%이다." if rows else f'{label}에서 유효한 {word} 구가 없다.'
            summaries[metric+'-'+side]=[first,f'{word} 순위는 조건을 충족한 {len(rows)}개 구만 표시했다.',
                '최신 주간은 신고 지연과 거래 구성 변화가 반영되는 잠정 통계이다.']
    return dict(headline='서울 아파트 매매·임대차의 구별 주간 변화를 점검함',
                executive=['매매·전세·월세를 구분해 최근 4주 ㎡당 중앙값의 전주비를 비교한다.',
                           '최근 주간은 신고 지연이 큰 잠정치이며, 표본이 부족한 구는 순위에서 제외한다.',
                           '전략기획팀은 거래량과 구성 차이를 확인하고 지역별 현안 점검 대상을 정해야 한다.'],tables=summaries)

def check_notes(notes):
    if not notes.get('headline') or len(notes.get('executive',[]))!=3: raise ValueError('제목·CEO 요약 필요')
    for metric in METRICS:
        for suffix in ('main','up','down'):
            lines=notes.get('tables',{}).get(metric+'-'+suffix,[])
            if len(lines)!=3 or not all(isinstance(s,str) and s.strip() for s in lines):
                raise ValueError('표별 정확히 3개 요약 문장 필요')

def content_hash(dataset,notes):
    content=json.dumps([dataset,notes],ensure_ascii=False,sort_keys=True,allow_nan=False).encode()
    return hashlib.sha256(content+Path(__file__).read_bytes()+(SKILL/'assets/report.html').read_bytes()).hexdigest()

def check_reviews(reviews, target):
    rounds=reviews.get('rounds',[])
    if not 1<=len(rounds)<=3: raise ValueError('평가는 최초 포함 최대 3회')
    for i,record in enumerate(rounds,1):
        if record.get('round')!=i: raise ValueError('평가 회차가 연속적이지 않음')
        for role in ('RED','SILVER','BLUE','GOLD'):
            score=record.get('scores',{}).get(role)
            if isinstance(score,bool) or not isinstance(score,(int,float)) or not math.isfinite(score) or not 0<=score<=10:
                raise ValueError('점수 형식 오류')
            if not record.get('evidence',{}).get(role): raise ValueError('평가 근거 누락')
    last=rounds[-1]
    if last.get('content_sha256')!=target: raise ValueError('검토 대상이 바뀜: 재검토 필요')
    if last.get('critical_findings') or min(last['scores'].values())<9.5: raise ValueError('5color 합격선 미달')
    return len(rounds), min(last['scores'].values())

def summaries(lines):
    return '<div class="table-summary">'+''.join('<p>'+html.escape(line)+'</p>' for line in lines)+'</div>'

def rate_cell(value):
    css='na' if value is None else 'rise' if value>0 else 'fall' if value<0 else ''
    return f'<td class="{css}">'+fmt(value,True)+(' %' if value is not None else '')+'</td>'

CHART_COLORS=('#2563eb','#e11d48','#059669','#9333ea','#ea580c')
CHART_DASHES=('', '9 4', '3 3', '10 3 2 3', '6 3 2 3 2 3')

def select_price_extremes(a, metric):
    """Rank current price levels, independently of weekly change-rate rankings."""
    valid=[dict(code=code,name=g['name'],**g['metrics'][metric]['latest'])
           for code,g in a['groups'].items()
           if g['metrics'][metric]['latest']['value'] is not None
           and g['metrics'][metric]['latest']['value']>0
           and g['metrics'][metric]['latest']['n']>=a['min_n']]
    high=sorted(valid,key=lambda r:(-r['value'],r['name']))[:5]
    high_codes={r['code'] for r in high}
    low=sorted((r for r in valid if r['code'] not in high_codes),
               key=lambda r:(r['value'],r['name']))[:5]
    return dict(high=high,low=low,eligible=len(valid))

def chart(a, metric, selected):
    series=[(r,a['groups'][r['code']]['metrics'][metric]['series']) for r in selected]
    points=[p['index'] for _,values in series for p in values if p['index'] is not None]
    if not points: return '<div class="empty-chart">최신 가격 순위에 포함할 유효 표본 없음</div>'
    low=min(95,min(points)); high=max(105,max(points)); pad=(high-low)*.1; low-=pad; high+=pad
    x=lambda i:45+i*435/51; y=lambda v:20+(high-v)/(high-low)*175
    svg=f'<svg viewBox="0 0 510 235" role="img" aria-label="{METRICS[metric]} 선택 구 52주 추이"><title>{METRICS[metric]} 가격 순위 선정 구 · 각 구 최초 유효 주=100</title>'
    for v in (low,100,high):
        svg+=f'<line x1="45" x2="480" y1="{y(v):.2f}" y2="{y(v):.2f}" stroke="#dbe3e9"/><text x="39" y="{y(v)+4:.2f}" text-anchor="end" font-size="11">{v:.0f}</text>'
    legend=[]
    for i,(row,values) in enumerate(series):
        color=CHART_COLORS[i]; dash=CHART_DASHES[i]
        style=f'fill="none" stroke="{color}" stroke-width="3" stroke-dasharray="{dash}"'
        segment=[]
        for j,p in enumerate(values):
            if p['index'] is None:
                if segment: svg+=f'<polyline points="{" ".join(segment)}" {style}/>';segment=[]
            else:
                xx,yy=x(j),y(p['index']); segment.append(f'{xx:.2f},{yy:.2f}')
                svg+=f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="2" fill="{color}"><title>{html.escape(row["name"])} {p["end"]}: {p["index"]:.2f}, N={p["n"]}</title></circle>'
        if segment: svg+=f'<polyline points="{" ".join(segment)}" {style}/>'
        swatch=f'<svg viewBox="0 0 28 8" aria-hidden="true"><line x1="0" y1="4" x2="28" y2="4" {style}/></svg>'
        legend.append(f'<li>{swatch}<span><b>{html.escape(row["name"])}</b> · {fmt(row["value"])} · N={row["n"]:,}</span></li>')
    first=series[0][1][0]['end']; last=series[0][1][-1]['end']
    svg+=f'<text x="45" y="222" font-size="11">{first}</text><text x="480" y="222" text-anchor="end" font-size="11">{last}</text></svg>'
    return svg+'<ul class="chart-legend">'+''.join(legend)+'</ul>'

def render(a, notes, approved=False, review_info=None):
    extracted_label=datetime.fromisoformat(a['extracted_at']).astimezone(KST).strftime('%Y.%m.%d %H:%M KST')
    blocks=[]
    for metric,label in METRICS.items():
        headers=''.join('<th>'+m+(' 누적' if date.fromisoformat(a['week_end']).day<calendar.monthrange(date.fromisoformat(a['week_end']).year,date.fromisoformat(a['week_end']).month)[1] and i==2 else '')+'</th>' for i,m in enumerate(a['months']))
        rows=''
        for group in a['groups'].values():
            value=group['metrics'][metric]; current=value['latest']
            rows+='<tr><th scope="row">'+group['name']+'</th>'+''.join(rate_cell(m['rate']) for m in value['monthly'])+rate_cell(current['rate'])+f'<td>{current["n"]:,}</td><td>{current["week_n"]:,}</td></tr>'
        blocks.append(f'<section class="market" id="{metric}"><h2>{label} 구별 비교</h2><p class="unit">월간: ㎡당 중앙값 전월비 / 주간: 4주 이동 중앙값 전주비 / N: 계약 건수</p><table id="{metric}-main"><thead><tr><th>자치구</th>{headers}<th>최근 주간</th><th>4주 N</th><th>해당 주 N</th></tr></thead><tbody>{rows}</tbody></table>{summaries(notes["tables"][metric+"-main"])}</section>')
    graphs='<section id="charts"><h2>가격 상위·하위 5개 구의 52주 추이</h2><p class="unit">지표별 최신 4주 ㎡당 중앙값으로 선정하며 주간 상승률 순위와 다름. 그래프는 각 구 최초 유효 주=100으로 환산한 변화 추이이며 가격 수준 자체가 아님. 패널별 세로축이 다르며 결측은 선을 끊음. 공식 가격지수가 아닌 표본 통계.</p>'
    for metric,label in METRICS.items():
        selected=select_price_extremes(a,metric)
        unit='만원/㎡/월 · 보증금 연 4% 환산' if metric=='rent' else '만원/㎡'
        graphs+=f'<div class="price-market"><h3>{label}</h3><p class="unit">선정 가능한 구 {selected["eligible"]}개 · 최신 4주 N≥{a["min_n"]} · 범례 숫자는 최신 가격({unit})과 표본 N. 유효 구가 10개 미만이면 상위 구를 먼저 선정하고 하위 구와 중복하지 않음.</p><div class="price-pair">'
        for side,word in [('high','상위'),('low','하위')]:
            rows=selected[side]
            graphs+=f'<article class="small-chart" data-metric="{metric}" data-price-side="{side}"><h4>가격 {word} {len(rows)}개 구</h4>'+chart(a,metric,rows)+'</article>'
        graphs+='</div></div>'
    graphs+='</section>'
    ranks='<section id="ranks"><h2>주간 상승·하락 상위 구</h2><p class="unit">표본 조건을 충족한 양수·음수만 각각 정렬. 지표별 순위이며 매매와 임대차를 합산하지 않음.</p>'
    for metric,label in METRICS.items():
        ranks+='<div class="rank-market"><h3>'+label+'</h3><div class="rank-pair">'
        for side,word in [('up','상승'),('down','하락')]:
            selected=a['rankings'][metric][side]; rows=''
            for i,r in enumerate(selected,1):
                rows+=f'<tr><td>{i}</td><th scope="row">{r["name"]}</th>'+rate_cell(r['rate'])+f'<td>{r["n"]}</td></tr>'
            if not rows: rows='<tr><td colspan="4">해당 방향의 유효 표본 없음</td></tr>'
            ranks+=f'<div class="rank-block"><h4>{word} 상위 {len(selected)}개 구</h4><table id="{metric}-{side}"><thead><tr><th>순위</th><th>자치구</th><th>주간 변화율</th><th>4주 N</th></tr></thead><tbody>{rows}</tbody></table>{summaries(notes["tables"][metric+"-"+side])}</div>'
        ranks+='</div></div>'
    ranks+='</section>'
    status='5color 검토 완료' if approved else '검토 전 초안 · CEO 보고 확정본 아님'
    if a['synthetic']: status='검증용 합성 데이터 · 실제 거래자료가 아님'
    if not a['complete']: status+=' · 수집 범위 불완전'
    review_line=f'검토 {review_info[0]}회, 평가자 최저 {review_info[1]:.1f}점. 참고 평가이며 통계적 정확도의 보증이 아님.' if review_info else '5color 검토 결과는 최종 확정 시 별도 기록.'
    body=f'<header class="report-header"><div class="eyebrow">SEOUL HOUSING WEEKLY</div><p class="report-type">CEO 주간 시장 점검</p><h1>{html.escape(notes["headline"])}</h1><div class="meta">기준 주간 {a["week_start"]} ~ {a["week_end"]}<br>보고 주차 {a["report_date"]} · 추출 {extracted_label}</div><p class="status">{status}</p><p class="caution">최신 주간은 신고·정정 지연이 반영되는 잠정치이다. 단지·면적·층·계약 구성의 차이가 중앙값 변화에 포함된다.</p></header><section class="executive"><h2>주간 판단과 확인 과제</h2>'+''.join('<p>'+html.escape(s)+'</p>' for s in notes['executive'])+'</section>'
    body+=''.join(blocks)+graphs+ranks
    body+='<section id="method"><h2>산식·해석 범위·출처</h2><ol><li>주간 변화율: 이번 일요일 종료 최근 4주 ㎡당 중앙값 / 직전 일요일 종료 최근 4주 ㎡당 중앙값 − 1. 두 창은 3주가 겹치며 각 N≥20인 경우만 계산한다.</li><li>매매는 매매금액/㎡, 전세는 월세 0인 거래의 보증금/㎡이다. 월세는 (월세 + 보증금 × 0.04 / 12)/㎡이다. 연 4%는 보고서 비교용 고정 가정이며 법정·시장 전환율이 아니다.</li><li>월간 표는 최근 3개월만 표시한다. 진행 중인 달은 1일부터 기준 주간 종점까지와 전월 동일일수를 비교한다. 완료된 달은 월 전체를 비교한다.</li><li>신규·갱신 계약을 합산한다. 해제 거래, 필수값 누락·비정상값을 제외한다. 표본 부족은 N/A로 표시하며 그래프는 보간하지 않는다.</li><li>조회 시각의 계약일 기준 표본 통계이다. 동일주택을 통제한 가격지수나 과거 신고접수 시점의 재현 자료가 아니다. 최근 수치는 향후 신고·정정에 따라 바뀐다.</li></ol><p>전수 수집 확인: '+str(a['source_count'])+'개 구·월·API 묶음. 오류 '+str(len(a['errors']))+'건. 상세 건수와 제외 내역은 dataset.json에 기록.</p><ul>'+''.join(f'<li><a href="{url}" target="_blank" rel="noopener noreferrer">국토교통부 아파트 {name} 실거래가 자료</a></li>' for name,url in SOURCES.items())+'</ul><p class="unit">'+review_line+'</p></section><footer>서울 아파트 실거래 주간 점검 · 내부 경영회의용 분석 · 자료: 국토교통부 공공데이터포털</footer>'
    template=(SKILL/'assets/report.html').read_text(encoding='utf-8')
    return template.replace('__TITLE__',html.escape(notes['headline'])).replace('__BODY__',body)

def build(dataset_path, notes_path=None, reviews_path=None, final=False):
    path=Path(dataset_path); dataset=json.loads(path.read_text(encoding='utf-8'))
    analysis=analyze(dataset); validate_analysis(analysis); out=path.parent
    notes=json.loads(Path(notes_path).read_text(encoding='utf-8')) if notes_path else default_notes(analysis)
    check_notes(notes); target=content_hash(dataset,notes)
    save(out/'analysis.json',analysis)
    if not notes_path: save(out/'notes.json',notes)
    save(out/'review-target.json',dict(content_sha256=target,report_date=analysis['report_date']))
    review_info=None
    if final:
        if not analysis['complete'] or analysis['errors'] or analysis['synthetic']:
            raise ValueError('수집 불완전·오류·합성 데이터는 최종 발행 불가')
        if not reviews_path: raise ValueError('5color 검토 기록 필요')
        review_info=check_reviews(json.loads(Path(reviews_path).read_text(encoding='utf-8')),target)
    name=analysis['report_date']+'_서울아파트주간_'+('FINAL' if final else 'DRAFT')+'.html'
    output=out/name; output.write_text(render(analysis,notes,final,review_info),encoding='utf-8')
    print(json.dumps(dict(html=str(output.resolve()),review_target=target,status='FINAL' if final else 'DRAFT'),ensure_ascii=False))
    return output

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    collect=sub.add_parser('collect'); collect.add_argument('--workspace',type=Path,default=DEFAULT_WORKSPACE)
    collect.add_argument('--date'); collect.add_argument('--district',choices=list(DISTRICTS))
    collect.add_argument('--month',help='검증용 단일 월. 전체 보고서 발행에는 사용 불가')
    collect.add_argument('--max-requests',type=int,default=1200)
    collect.add_argument('--concurrency',type=int,choices=[1,2,3,4],default=2)
    builder=sub.add_parser('build'); builder.add_argument('--dataset',required=True)
    builder.add_argument('--notes'); builder.add_argument('--reviews'); builder.add_argument('--final',action='store_true')
    args=parser.parse_args()
    if args.command=='collect':
        key=(os.environ.get('DATA_GO_KR_API_KEY')
             or dotenv_values(args.workspace/'.env').get('DATA_GO_KR_API_KEY')
             or dotenv_values(SKILL/'.env').get('DATA_GO_KR_API_KEY')
             or dotenv_values(args.workspace/'real-estate-mcp/.env').get('DATA_GO_KR_API_KEY',''))
        if not key: raise SystemExit('DATA_GO_KR_API_KEY가 설정되지 않음')
        for name in ('httpx','httpcore'): logging.getLogger(name).setLevel(logging.WARNING)
        result=asyncio.run(Collector(args.workspace,key,args.max_requests,concurrency=args.concurrency).collect(args.date,
            [args.district] if args.district else None,[args.month] if args.month else None))
        folder=args.workspace/'real-estate-weekly/reports'/result['report_date']
        if args.district or args.month: folder=folder/'smoke'
        output=folder/'dataset.json'; save(output,result)
        print(json.dumps(dict(dataset=str(output),complete=result['complete'],requests=result['request_count'],
                              records=len(result['records']),sources=len(result['sources']),errors=result['errors'][:3]),ensure_ascii=False))
        if result['errors']: return 2
    else: build(args.dataset,args.notes,args.reviews,args.final)
    return 0

if __name__=='__main__':
    sys.exit(main())
