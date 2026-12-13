"""Create a narrowly scoped, source-pinned review of the actual host publisher."""
from hashlib import sha256
from pathlib import Path

root=Path(__file__).resolve().parents[1]
target=root/'nwp_upload.live.php'
raw=target.read_bytes()
assert sha256(raw).hexdigest()=='b9d1e806ce81e34d3a28285c487af301fe8561c399aa6a5c9bcd5ad97d1abd50'
text=raw.decode('utf-8')

def replace(a: str,b: str) -> None:
    """Change one and only one known occurrence of the server integration seam."""
    global text
    assert text.count(a)==1,a[:100]
    text=text.replace(a,b,1)

# New action is separate from all legacy file behaviors. The GET capability probe
# touches no config and does not run as part of the world-only route.
replace("""if (($_SERVER['REQUEST_METHOD']??'')!=='POST') { header('Allow: POST'); jout(['error'=>'POST only'],405); }
$a=$_GET['a']??'';
$worldRoute=defined('METSTAT_WORLD_RELEASE_ROUTE') && METSTAT_WORLD_RELEASE_ROUTE===true;""",
"""$a=$_GET['a']??'';
$worldRoute=defined('METSTAT_WORLD_RELEASE_ROUTE') && METSTAT_WORLD_RELEASE_ROUTE===true;
$seasonalPairRoute=!$worldRoute && $a==='sfc_pair_v1';
if ($seasonalPairRoute) {
    require_once __DIR__.'/sfc_pair_lib/seasonal_pair_endpoint.php';
    if (($_SERVER['REQUEST_METHOD']??'')==='GET' && ($_GET['capability']??null)==='1' && !isset($_GET['name'])) {
        $result=MetStatSeasonalPairEndpoint::response('', '', 'GET', $_GET, $_SERVER, false, static fn(int $limit)=>null);
        jout($result,$result['status']);
    }
}
if (($_SERVER['REQUEST_METHOD']??'')!=='POST') { header('Allow: POST'); jout(['error'=>'POST only'],405); }""")
replace("""$C=jload("$DIR/mx_config.json",null); if (!$C) jout(['error'=>'config'],500);""",
"""if ($seasonalPairRoute && (isset($_GET['key']) || isset($_POST['key']) || !isset($_SERVER['HTTP_X_UPLOAD_KEY']))) {
    jout(['error'=>'seasonal pair requires header authentication'],403);
}
$C=jload("$DIR/mx_config.json",null); if (!$C) jout(['error'=>'config'],500);""")
replace("""'worldsync','worldbatch','worldrelease','worldreviewedfull'],true))""",
"""'worldsync','worldbatch','worldrelease','worldreviewedfull','sfc_pair_v1'],true))""")
replace("""if ($a === 'sfput') {                       // r86:""",
"""if ($seasonalPairRoute) {
    $SD="$DATA/sfc";
    ms14_path($SD);
    $private=dirname($DIR,2).'/.metstat_ui_rollback_private';
    if (!is_dir($private) || is_link($private) || !is_dir($SD)) jout(['error'=>'seasonal storage unavailable'],503);
    $result=MetStatSeasonalPairEndpoint::response(
        $SD,$private.'/.seasonal-pair-release.lock','POST',$_GET,$_SERVER,true,
        static fn(int $cap)=>ms14_read('php://input',$cap)
    );
    jout($result,$result['status']);
}
if ($a === 'sfput') {                       // r86:""")
replace("""    if (!preg_match('~^[a-z0-9_]{1,40}\\.json$~D', $n)) jout(['error' => 'name'], 400);
    $b = ms14_read('php://input',64*1048576);""",
"""    if (!preg_match('~^[a-z0-9_]{1,40}\\.json$~D', $n)) jout(['error' => 'name'], 400);
    if ($n==='sfc_persian_overlap_v1.json'||str_starts_with($n,'sfcov1_')) jout(['error'=>'conditional seasonal write required'],400);
    $b = ms14_read('php://input',64*1048576);""")
out=root/'reader'/'nwp_upload.review-only.php'
out.write_text(text,encoding='utf-8')
print(sha256(out.read_bytes()).hexdigest())
