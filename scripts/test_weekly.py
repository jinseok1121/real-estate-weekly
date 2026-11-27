"""Deterministic checks. All generated prices are explicitly synthetic."""
import asyncio
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from defusedxml.ElementTree import fromstring
import weekly as w

def fixture():
    monday,end=w.report_period('2026-11-23'); records=[]
    for idx,code in enumerate(w.DISTRICTS):
        for week in range(60):
            day=end-timedelta(weeks=59-week)
            slope=(idx+1)/100 if idx<12 else -(idx-11)/100
            for metric,base in [('sale',1000),('jeonse',500),('rent',2)]:
                for sample in range(25):
                    value=base*(1+slope*week/100)+sample*.001
                    records.append(dict(code=code,date=day.isoformat(),metric=metric,value=value,area=84))
    return dict(report_date=monday.isoformat(),week_end=end.isoformat(),extracted_at='2026-11-23T09:00:00+09:00',
                districts=w.DISTRICTS,months=w.needed_months(end),window_weeks=4,min_n=20,
                rent_conversion=.04,complete=True,synthetic=True,records=records,sources=[],errors=[])

class WeeklyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset=fixture();cls.analysis=w.analyze(cls.dataset)

    def test_korean_calendar_and_history(self):
        self.assertEqual(w.report_period('2026-11-27'),(date(2026,11,23),date(2026,11,22)))
        self.assertEqual(w.report_period('2026-11-30')[1],date(2026,11,29))
        self.assertLessEqual(w.needed_months(date(2026,11,22))[0],'202510')
        w.validate_analysis(self.analysis)
        self.assertEqual(len(self.analysis['groups']['11440']['metrics']['sale']['series']),52)
        self.assertEqual(len(self.analysis['months']),3)

    def test_rates_and_rank_signs(self):
        a=self.analysis
        for metric in w.METRICS:
            up=a['rankings'][metric]['up'];down=a['rankings'][metric]['down']
            self.assertEqual(len(up),5);self.assertEqual(len(down),5)
            self.assertTrue(all(r['rate']>0 for r in up));self.assertTrue(all(r['rate']<0 for r in down))
            self.assertEqual([r['rate'] for r in up],sorted([r['rate'] for r in up],reverse=True))
        latest=a['groups']['11110']['metrics']['sale']['latest']
        self.assertEqual(latest['n'],100);self.assertEqual(latest['week_n'],25)

    def test_sparse_is_not_zero(self):
        d=dict(self.dataset,records=[r for r in self.dataset['records'] if r['code']!='11110'])
        a=w.analyze(d); point=a['groups']['11110']['metrics']['sale']['latest']
        self.assertIsNone(point['rate']);self.assertIsNone(point['value'])
        self.assertFalse(any(r['code']=='11110' for r in a['rankings']['sale']['up']))

    def test_rent_conversion_and_missing_value(self):
        xml='<item><dealYear>2026</dealYear><dealMonth>10</dealMonth><dealDay>1</dealDay><excluUseAr>50</excluUseAr><deposit>30,000</deposit><monthlyRent>100</monthlyRent></item>'
        record,reason=w.normalize(fromstring(xml),'rent','11440')
        self.assertIsNone(reason);self.assertEqual(record['metric'],'rent');self.assertEqual(record['value'],4)
        record,reason=w.normalize(fromstring(xml.replace('<monthlyRent>100</monthlyRent>','')),'rent','11440')
        self.assertIsNone(record);self.assertEqual(reason,'invalid')
        record,reason=w.normalize(fromstring(xml.replace('</item>','<cdealType>O</cdealType></item>')),'rent','11440')
        self.assertEqual(reason,'cancelled')

    def test_complete_pagination(self):
        class Fake(w.Collector):
            async def request(self,client,kind,code,month,page):
                item='<item><dealYear>2026</dealYear><dealMonth>10</dealMonth><dealDay>1</dealDay><excluUseAr>50</excluUseAr><dealAmount>100,000</dealAmount></item>'
                xml=f'<response><body><totalCount>3</totalCount><items>{item*(2 if page==1 else 1)}</items></body></response>'
                return fromstring(xml),xml
        with tempfile.TemporaryDirectory() as folder:
            result=asyncio.run(Fake(folder,'test-only',page_size=2).fetch_month(None,'trade','11440','202610'))
            self.assertEqual(result['pages'],2);self.assertEqual(result['raw_count'],3)
            self.assertEqual(len(result['records']),3) # Equal visible fields can be separate contracts.

    def test_review_bound_and_content_binding(self):
        record=dict(round=1,content_sha256='a',critical_findings=[],scores={k:9.5 for k in ('RED','SILVER','BLUE','GOLD')},evidence={k:'test fixture only' for k in ('RED','SILVER','BLUE','GOLD')})
        self.assertEqual(w.check_reviews({'rounds':[record]},'a'),(1,9.5))
        with self.assertRaises(ValueError):w.check_reviews({'rounds':[record]},'b')
        with self.assertRaises(ValueError):w.check_reviews({'rounds':[dict(record,round=i) for i in range(1,5)]},'a')
        low=dict(record,scores=dict(record['scores'],SILVER=9.4))
        with self.assertRaises(ValueError):w.check_reviews({'rounds':[low]},'a')

    def test_fixture_cannot_be_final(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'dataset.json';w.save(path,self.dataset)
            with self.assertRaises(ValueError):w.build(path,final=True)

if __name__=='__main__':
    unittest.main()
