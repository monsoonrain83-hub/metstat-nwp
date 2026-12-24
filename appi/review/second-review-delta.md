# APPI final independent-review response (revised candidate, no live publication)
Review exact minimal corrections and evidence below; report only new real high-risk bugs or test gaps, not wholesale rewrite. The prior scientific scope/ordinary UI remains unchanged. Native weather grids and independent CAMS composition retain exact source identities. 
P0 theoretical 1440×721 is native GRIB before crop, NOT web packed field. Actual authentic wide .25 225×377×3 max508,950 B per int16 field (theoretical int32 max1,017,900<2M), total7,634,250. .1 Iran 156×211×3 max197,496 B (int32 394,992), total2,962,440. CAMS 141×236 max399,312, total2,262,768. Population max131,664. Existing raw wide10,183,894 correctly fails 8M asset cap; lossless gzip3,358,687. Keep 2M per field and8M asset caps.
P1 scope critique false in actual authentic full 60-row producer artifact: BOTH physical-model rows intentionally reference all four descriptors cams/iran/wide/population. Actual compressed dual60 and 9-only30 with four descriptors, 28-only30 with three descriptors passed; CLI output scope correctly controls asset set, no row-m change. Legacy raw both-model60 also passed.
Genuine fixes: explicit operator-approved current compatible reader asset+SHA/SRI, no hardcoded historical version. Bounded read-only index+script identity check before heavy acquisition when sources ready, again immediately before POST; compressed actual bundle rejected when flag false. Exact actual index/script mock pass; stale index, wrong SRI/bytes, duplicate old core, wrong crossorigin, missing/wrong identity rejected; future explicitly approved hash accepted. No credential data in request, no retries/redirects. Archive exact allowlist/count/bytes/hash, symlink/executable/extra path rejected, no extraction; 9 path mutations tested.
Actual browser cache: max3 entries, aggregate20M decoded reserved before inflate, per-table16M (wide all int32 theoretical 15.27M fits), max2 distinct pending, byte count part of identity, same-key dedup, cancellation of old inspector on changed asset set; actual seven real wide assets tested, peak retained 15.4MB and stale inspector suppressed. Existing raw+gzip real native .1/.25/.4 field values, day windows, 72h persist, point tooltip and ordinary GFS original hook all pass. No actual site deployment claimed.
Source current fresh 00Z IFS .25 13/13 indexes, CAMS 25/25 HEAD separately now recovered; raw acquisition being handled by separate producer task. No historical archive can be published.

Exact new core SHA256 3bf709ec48536633e813634d5295a837a4901c582f33e63c3d0a6c6f9ae18945; index SHA256 03b3ae7af8635897b7b2388da7598c1a22a2e3ba4d787660fc272d0cba952ab0; SRI sha256-O/cJ7EhTZjPoE2NNUpWoN6SQHFgvM+Y8PQpsb5rhiUU=; revised ci_runner.py SHA256 5bdfc7ed47ccf0615abc6c8fafef22db912b4260c98ae4247078a02a7f1b70c4. Original active core/index exact baseline, reversing the same two APPI-only anchors produces original bytes.

## Reader closure exact delta since prior independently reviewed packet
```diff
--- prior
+++ revised
@@ -4,2 +4,11 @@
-const APPIDIAG_CAP=8000000, APPIDIAG_FIELD_CAP=2000000, APPIDIAG_TOTAL_CAP=32000000;
-const appiDiagCache=new Map();
+const APPIDIAG_CAP=8000000, APPIDIAG_FIELD_CAP=2000000, APPIDIAG_TOTAL_CAP=16000000;
+const APPIDIAG_CACHE_CAP=20000000,APPIDIAG_CACHE_ENTRIES=3,APPIDIAG_MAX_PENDING=2;
+const appiDiagCache=new Map();let appiDiagPending=0,appiDiagInspector=null;
+function appiDiagBudget(){return [...appiDiagCache.values()].reduce((n,e)=>n+e.decoded,0)}
+function appiDiagTrim(exempt,need=0,slots=0){
+  while(appiDiagCache.size+slots>APPIDIAG_CACHE_ENTRIES||appiDiagBudget()+need>APPIDIAG_CACHE_CAP){
+    const victim=[...appiDiagCache.entries()].find(([,e])=>e!==exempt&&!e.pending);
+    if(!victim)throw new Error('diagnostic cache busy');appiDiagCache.delete(victim[0]);
+  }
+}
+function appiDiagCheckSignal(signal){if(signal?.aborted)throw new Error('diagnostic cancelled')}
@@ -12 +21 @@
-async function appiDiagExactBytes(stream,expected,errorLabel){
+async function appiDiagExactBytes(stream,expected,errorLabel,signal){
@@ -16 +25 @@
-    while(true){const {done,value}=await reader.read();if(done)break;
+    while(true){appiDiagCheckSignal(signal);const {done,value}=await reader.read();if(done)break;
@@ -23,3 +32,15 @@
-async function appiDiagLoad(d,fetcher=fetch){
-  const url=appiDiagUrl(d), key=url+'#'+d.sha256;
-  if(appiDiagCache.has(key)){const p=appiDiagCache.get(key);appiDiagCache.delete(key);appiDiagCache.set(key,p);const t=await p;for(const k of ['source','cycle','valid_start','valid_end','resolution'])if(t[k]!==d[k])throw new Error('cached diagnostic provenance mismatch');return t;}
+async function appiDiagLoad(d,fetcher=fetch,signal){
+  appiDiagCheckSignal(signal);
+  const url=appiDiagUrl(d), key=url+'#'+d.sha256+'#'+d.bytes;
+  // An obsolete inspector may have cancelled a pending table. Let its
+  // termination settle once before accepting a replacement, without an
+  // unbounded queue or retrying an external failed response.
+  const cancelled=[...appiDiagCache.values()].filter(e=>e.pending&&e.controller.signal.aborted);
+  if(cancelled.length)await Promise.allSettled(cancelled.map(e=>e.promise));
+  appiDiagCheckSignal(signal);
+  if(appiDiagCache.has(key)){const e=appiDiagCache.get(key);appiDiagCache.delete(key);appiDiagCache.set(key,e);const t=await e.promise;appiDiagCheckSignal(signal);if(e.bytes!==d.bytes)throw new Error('cached diagnostic size mismatch');for(const k of ['source','cycle','valid_start','valid_end','resolution'])if(t[k]!==d[k])throw new Error('cached diagnostic provenance mismatch');return t;}
+  if(appiDiagPending>=APPIDIAG_MAX_PENDING)throw new Error('diagnostic requests busy');
+  appiDiagTrim(null,0,1);
+  const ac=new AbortController(),entry={controller:ac,bytes:d.bytes,decoded:0,pending:true,promise:null};
+  const abort=()=>ac.abort();signal?.addEventListener('abort',abort,{once:true});
+  appiDiagCache.set(key,entry);appiDiagPending++;
@@ -27 +48 @@
-    const ac=new AbortController(),timer=setTimeout(()=>ac.abort(),20000);
+    const timer=setTimeout(()=>ac.abort(),20000);
@@ -32 +53 @@
-      bytes=await appiDiagExactBytes(r.body,d.bytes,'diagnostic response');
+      bytes=await appiDiagExactBytes(r.body,d.bytes,'diagnostic response',ac.signal);
@@ -34 +55 @@
-    if(!globalThis.crypto?.subtle)throw new Error('diagnostic integrity unavailable');
+    appiDiagCheckSignal(ac.signal);if(!globalThis.crypto?.subtle)throw new Error('diagnostic integrity unavailable');
@@ -46 +67 @@
-    let total=0;
+    let total=0;const prepared=[];
@@ -53,0 +75,7 @@
+      prepared.push([q,expected]);
+    }
+    // Reserve decoded cache bytes before inflating any field. LRU eviction
+    // affects completed tables only; pending reservations remain accounted.
+    appiDiagTrim(entry,total);entry.decoded=total;
+    for(const [q,expected] of prepared){
+      appiDiagCheckSignal(ac.signal);
@@ -58 +86 @@
-        raw=await appiDiagExactBytes(new Blob([encoded]).stream().pipeThrough(new DecompressionStream('gzip')),expected,'diagnostic gzip');
+        raw=await appiDiagExactBytes(new Blob([encoded]).stream().pipeThrough(new DecompressionStream('gzip')),expected,'diagnostic gzip',ac.signal);
@@ -63 +91 @@
-    return t;
+    appiDiagCheckSignal(ac.signal);return t;
@@ -65,3 +93,3 @@
-  appiDiagCache.set(key,request);
-  while(appiDiagCache.size>6)appiDiagCache.delete(appiDiagCache.keys().next().value);
-  try{return await request}catch(e){if(appiDiagCache.get(key)===request)appiDiagCache.delete(key);throw e}
+  entry.promise=request;
+  try{return await request}catch(e){if(appiDiagCache.get(key)===entry)appiDiagCache.delete(key);throw e}
+  finally{entry.pending=false;appiDiagPending--;signal?.removeEventListener('abort',abort)}
@@ -96 +124,2 @@
-async function appiDiagnostic(row,lon,lat,fetcher=fetch){
+async function appiDiagnostic(row,lon,lat,fetcher=fetch,signal){
+  appiDiagCheckSignal(signal);
@@ -99 +128 @@
-  const c=await appiDiagLoad(d.cams,fetcher),cp=appiDiagNearest(c,lat,lon);
+  const c=await appiDiagLoad(d.cams,fetcher,signal),cp=appiDiagNearest(c,lat,lon);
@@ -106,2 +135,2 @@
-    const w=await appiDiagLoad(wd,fetcher),wp=appiDiagNearest(w,lat,lon);weather=appiDiagSummary(w,wp,day);
-  }catch(_){}
+    const w=await appiDiagLoad(wd,fetcher,signal),wp=appiDiagNearest(w,lat,lon);weather=appiDiagSummary(w,wp,day);
+  }catch(_){appiDiagCheckSignal(signal)}
@@ -110,2 +139,2 @@
-      const p=await appiDiagLoad(pd,fetcher);population=appiDiagValue(p,'population',appiDiagNearest(p,lat,lon),0);
-    }catch(_){}
+      const p=await appiDiagLoad(pd,fetcher,signal);population=appiDiagValue(p,'population',appiDiagNearest(p,lat,lon),0);
+    }catch(_){appiDiagCheckSignal(signal)}
@@ -113 +142 @@
-  return {composition,weather,population,day,windowHours:24};
+  appiDiagCheckSignal(signal);return {composition,weather,population,day,windowHours:24};
@@ -117,0 +147,3 @@
+  const identity=Object.values(meta.diagnostic_assets).map(d=>d.url+'#'+d.sha256+'#'+d.bytes).sort().join('|');
+  if(!appiDiagInspector||appiDiagInspector.identity!==identity){appiDiagInspector?.controller.abort();appiDiagInspector={identity,controller:new AbortController()};}
+  const signal=appiDiagInspector.controller.signal;
@@ -120 +152 @@
-  const active=()=>panel.isConnected&&box.contains(panel)&&current();
+  const active=()=>!signal.aborted&&panel.isConnected&&box.contains(panel)&&current();
@@ -122 +154 @@
-  void appiDiagnostic(row,lon,lat).then(d=>{
+  void appiDiagnostic(row,lon,lat,fetch,signal).then(d=>{

```

## Producer gate exact delta since prior independently reviewed packet
```diff
--- prior
+++ revised
@@ -144 +144,50 @@
-def verify_scope_bundle(path,plan,model=None):
+def approved_reader_identity(asset,sha256):
+ """Explicit operator-approved compatible content-addressed reader, not a hardcoded version."""
+ import re,base64
+ if not isinstance(asset,str) or not isinstance(sha256,str) or not re.fullmatch(r'[a-f0-9]{64}',sha256) or not re.fullmatch(r'ms_online_[a-z0-9_]+_[a-f0-9]{16}\.js',asset) or not asset.endswith('_'+sha256[:16]+'.js'):
+  raise ValueError('compressed APPI requires approved reader asset and exact SHA256')
+ return '/'+asset,'sha256-'+base64.b64encode(bytes.fromhex(sha256)).decode()
+
+def bounded_reader_get(url,limit,kind):
+ """Credential-free read-only GET; no redirects/retries, exact bounded bytes."""
+ import requests,time
+ deadline=time.monotonic()+30
+ with requests.get(url,timeout=(10,20),allow_redirects=False,headers={'Cache-Control':'no-cache','Pragma':'no-cache','Accept':'text/html' if kind=='index' else 'application/javascript'},stream=True)as r:
+  if r.status_code!=200:raise RuntimeError('approved reader unavailable')
+  mime=r.headers.get('Content-Type','').split(';',1)[0].strip().lower()
+  if mime not in (('text/html','application/xhtml+xml') if kind=='index' else ('text/javascript','application/javascript','application/x-javascript','text/ecmascript','application/ecmascript')):raise ValueError('approved reader content type')
+  data=bytearray()
+  for chunk in r.iter_content(chunk_size=65536):
+   if time.monotonic()>deadline:raise TimeoutError('approved reader deadline')
+   data.extend(chunk)
+   if len(data)>limit:raise ValueError('approved reader response cap')
+  return bytes(data)
+
+def verify_approved_reader(host,asset,sha256,getter=None):
+ """Must pass immediately before compressed publication; index SRI + actual asset bytes."""
+ import hashlib,re
+ from html.parser import HTMLParser
+ expected_path,expected_sri=approved_reader_identity(asset,sha256)
+ origin=checked_host(host).removesuffix('/online')
+ getter=getter or bounded_reader_get
+ class ReaderHTML(HTMLParser):
+  def __init__(self):
+   super().__init__(convert_charrefs=True);self.matches=[]
+  def handle_starttag(self,tag,attrs):
+   if tag!='script':return
+   sources=[v for k,v in attrs if k=='src']
+   if any(isinstance(v,str) and urlparse(v).path.lstrip('/').startswith('ms_online_') and '/' not in urlparse(v).path.lstrip('/') for v in sources):
+    if len({k for k,_ in attrs})!=len(attrs):raise ValueError('duplicate reader attributes')
+    self.matches.append(dict(attrs))
+ html=getter(origin+'/index.html',1_000_000,'index')
+ if not isinstance(html,bytes) or not 0<len(html)<=1_000_000:raise ValueError('approved index size')
+ parser=ReaderHTML();parser.feed(html.decode('utf-8','strict'));parser.close()
+ if len(parser.matches)!=1:raise ValueError('expected one active core reader')
+ tag=parser.matches[0]
+ if tag.get('src')!=expected_path or tag.get('integrity')!=expected_sri or tag.get('crossorigin')!='anonymous' or tag.get('type','') not in ('','text/javascript','application/javascript'):
+  raise ValueError('active index does not reference approved reader SRI')
+ raw=getter(origin+expected_path,8_000_000,'script')
+ if not isinstance(raw,bytes) or not 0<len(raw)<=8_000_000 or hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('approved reader asset SHA mismatch')
+ return expected_sri
+
+def verify_scope_bundle(path,plan,model=None,*,codec_policy=None):
@@ -150,0 +200 @@
+ if not set(wanted)<=set(REQUIRED_MODELS):raise ValueError('unsupported exact model scope')
@@ -153,0 +204,6 @@
+  # Do not extract archive paths. Only exact positively enumerated regular
+  # files are accepted; reject symlink/special-entry metadata by construction.
+  import stat
+  for info in z.infolist():
+   mode=(info.external_attr>>16)&0xFFFF
+   if info.is_dir() or (stat.S_IFMT(mode) not in (0,stat.S_IFREG)) or mode&0o111:raise ValueError('non-regular ZIP entry')
@@ -154,0 +211 @@
+  if len(names)>128 or sum(i.file_size for i in z.infolist() if i.filename!='catalog.json')>50_000_000:raise ValueError('bundle raw cap')
@@ -170 +227,3 @@
-    if source!='WorldPop':
+    if source=='WorldPop':
+     if not isinstance(q.get('cycle'),str) or not re.fullmatch(r'20\d{2}',q['cycle']) or q.get('valid_start') is not None or q.get('valid_end') is not None:raise ValueError('static diagnostic provenance')
+    else:
@@ -177 +236,8 @@
-    if name not in diagnostic_identity and hashlib.sha256(z.read(name)).hexdigest()!=q['sha256']:raise ValueError('diagnostic integrity')
+    if name not in diagnostic_identity:
+     raw=z.read(name)
+     if hashlib.sha256(raw).hexdigest()!=q['sha256']:raise ValueError('diagnostic integrity')
+     if codec_policy is not None:
+      doc=json.loads(raw)
+      if not isinstance(doc,dict) or not isinstance(doc.get('fields'),dict) or not doc['fields'] or any(doc.get(k)!=q.get(k) for k in ('source','cycle','valid_start','valid_end','resolution')):raise ValueError('diagnostic codec manifest')
+      for field in doc['fields'].values():
+       if not isinstance(field,dict) or ('codec' in field and (field['codec']!='gzip' or not codec_policy)):raise ValueError('compressed diagnostic requires reader gate')
@@ -185 +251 @@
- q=argparse.ArgumentParser();q.add_argument('--catalog',help='local manifest for dry-run planning');q.add_argument('--scratch',default='appi_scratch');q.add_argument('--out',default='appi_out');q.add_argument('--static',default='static');q.add_argument('--plan-only',action='store_true');q.add_argument('--publish',action='store_true');q.add_argument('--model',choices=('ecmwf','ecmwf9'));q.add_argument('--compress-native',action='store_true');a=q.parse_args()
+ q=argparse.ArgumentParser();q.add_argument('--catalog',help='local manifest for dry-run planning');q.add_argument('--scratch',default='appi_scratch');q.add_argument('--out',default='appi_out');q.add_argument('--static',default='static');q.add_argument('--plan-only',action='store_true');q.add_argument('--publish',action='store_true');q.add_argument('--model',choices=('ecmwf','ecmwf9'));q.add_argument('--compress-native',action='store_true');q.add_argument('--reader-asset',default=os.getenv('METSTAT_APPI_READER_ASSET'));q.add_argument('--reader-sha256',default=os.getenv('METSTAT_APPI_READER_SHA256'));a=q.parse_args()
@@ -204,0 +271 @@
+ if a.compress_native:approved_reader_identity(a.reader_asset,a.reader_sha256)
@@ -208,0 +276 @@
+ if a.compress_native:verify_approved_reader(host,a.reader_asset,a.reader_sha256)
@@ -219 +287,5 @@
- verify_scope_bundle(out,p,a.model)
+ verify_scope_bundle(out,p,a.model,codec_policy=a.compress_native)
+ if a.compress_native:
+  # Recheck immediately before the write: another approved UI release may
+  # have changed the index while the native source was being acquired.
+  verify_approved_reader(host,a.reader_asset,a.reader_sha256)

```
