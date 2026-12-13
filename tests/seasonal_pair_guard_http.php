<?php
declare(strict_types=1);
// Local-only integration fixture. Not a production HTTP route.
if (PHP_SAPI!=='cli-server' || !in_array($_SERVER['REMOTE_ADDR']??'', ['127.0.0.1','::1'], true)) {
    http_response_code(404);
    exit;
}
require dirname(__DIR__).'/host/seasonal_pair_endpoint.php';
$dir=getenv('SFC_TEST_DIRECTORY');
$path=parse_url($_SERVER['REQUEST_URI'],PHP_URL_PATH);
$name=$_GET['name']??'';
$method=$_SERVER['REQUEST_METHOD'];
if ($method==='GET' && preg_match('~^/online/data/sfc/([a-z0-9_]+\.json)$~D',$path,$m)) {
    $file=$dir.'/'.$m[1];
    if (!MetStatSeasonalPairGuard::handles($m[1]) || !is_file($file)) {
        http_response_code(404);
        exit;
    }
    header('Content-Type: application/json');
    readfile($file);
    exit;
}
header('Content-Type: application/json');

if ($path!=='/nwp_upload.php') {
    http_response_code(404);
    exit;
}
if ($method==='GET' && file_exists($dir.'/.no-contract')) {
    echo '{"ok":true}';
    exit;
}
$authorized=hash_equals('test-fixture-key',$_SERVER['HTTP_X_UPLOAD_KEY']??'');
if ($method==='POST' && $authorized && is_string($name) &&
    file_exists($dir.'/.stop-temperature') && str_starts_with($name,'sfcov1_tmean_')) {
    http_response_code(503);
    exit;
}
$r=MetStatSeasonalPairEndpoint::response(
    $dir, $dir.'/.release.lock', $method, $_GET, $_SERVER, $authorized,
    static function (int $limit) {
        $body=file_get_contents('php://input', false, null, 0, $limit+1);
        return is_string($body) && strlen($body)<=$limit ? $body : null;
    },
    (int)getenv('SFC_TEST_NOW')
);
if ($r===null) {
    http_response_code(404);
    exit;
}
http_response_code($r['status']);
if (file_exists($dir.'/.wrong-receipt')) {
    $r['sha256']=str_repeat('0',64);
}
echo json_encode($r,JSON_THROW_ON_ERROR);
