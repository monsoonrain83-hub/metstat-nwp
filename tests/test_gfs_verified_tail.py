from io import BytesIO
from datetime import datetime,timedelta
import json
import unittest
from urllib.error import HTTPError
from icon_end_gate import inspect_pacc_completion, verify_gfs_tail_files, REGIONS
run="2026121212"
def catalog(incomplete=False):
    begin=datetime.strptime(run,"%Y%m%d%H")
    patterns={"pacc":range(6,385,6),"p6":range(6,385,6),"p24":range(24,385,6),
              "t2m":tuple(range(0,121,3))+tuple(range(126,385,6))}
    entries=[dict(m="gfs",p=product,s=hour,r=region,
                  v=(begin+timedelta(hours=hour)).strftime("%Y%m%d%H"))
             for region in REGIONS for product,hours in patterns.items() for hour in hours
             if not (incomplete and product!="pacc" and hour>312)]
    return {"models":{"gfs":{"run":run}},"items":entries}
OLD=catalog(incomplete=True); LIVE=catalog()
class Response(BytesIO):
    status=206
    def __init__(self,data,url): super().__init__(data);self.url=url
    def geturl(self):return self.url
def transport(catalog,bad=()):
    visits=[]
    def get(q,timeout):
        url=q.full_url
        visits.append(url)
        if 'model_catalog.php' in url:return Response(json.dumps(catalog).encode(),url)
        if 'empty' in bad:return Response(b'<!doctype html> ',url)
        if '403' in bad:raise HTTPError(url,403,'Forbidden',{},None)
        if 'redirect' in bad:return Response(b'RIFF0000WEBPVP8L','https://other.invalid/image')
        if 'png' in bad and url.endswith('.png'):return Response(b'RIFF0000WEBPVP8L',url)
        if 'me/p6' in bad and '/me/p6_' in url:raise HTTPError(url,404,'missing',{},None)
        good=b'RIFF0000WEBPVP8L' if url.endswith('.webp') else b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
        return Response(good,url)
    return get,visits
class PublishedFiles(unittest.TestCase):
    def test_old_false_positive_never_queries_images(self):
        g,v=transport(OLD)
        ok,desc=inspect_pacc_completion('https://test.invalid/online','gfs',OLD['models']['gfs']['run'],REGIONS,g)
        self.assertFalse(ok);self.assertIn('iran/p24:318…384h',desc);self.assertEqual(len(v),1)
    def test_recovered_catalog_requires_nine_valid_sample_files(self):
        g,v=transport(LIVE)
        self.assertTrue(inspect_pacc_completion('https://test.invalid/online','gfs',run,REGIONS,g)[0])
        self.assertEqual(len(set(v)),10)
    def test_single_missing_sample_is_not_complete(self):
        g,v=transport(LIVE,('me/p6',))
        ok,s=inspect_pacc_completion('https://test.invalid/online','gfs',run,REGIONS,g)
        self.assertFalse(ok);self.assertIn('me/p6:+384h',s)
    def test_no_success_from_html_json_redirect_or_wrong_image_type(self):
        for mode,expected in [('empty',9),('403',9),('redirect',9),('png',6)]:
            g,_=transport(LIVE,(mode,))
            self.assertEqual(len(verify_gfs_tail_files('https://test.invalid/online',run,g)),expected,mode)
if __name__=='__main__':unittest.main(verbosity=2)
