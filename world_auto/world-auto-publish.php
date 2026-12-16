<?php
declare(strict_types=1);
/* Dedicated World-only entry point; does not alter or call the regional writer. */
@ini_set('display_errors', '0');
header('X-Content-Type-Options: nosniff');
header('Cache-Control: no-store');
function jout(array $reply, int $status=200): void {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode($reply, JSON_UNESCAPED_SLASHES);
    exit;
}
if (($_SERVER['REQUEST_METHOD'] ?? '') !== 'POST') {
    header('Allow: POST');
    jout(['error'=>'POST only'],405);
}
$operation=$_GET['a']??null;
if (!is_string($operation) || !in_array($operation,['world_status','world_put','world_commit','world_revert'],true)) {
    jout(['error'=>'World-only operation'],400);
}
if (isset($_GET['key'])||isset($_POST['key'])||!isset($_SERVER['HTTP_X_UPLOAD_KEY'])) {
    jout(['error'=>'World publisher requires header authentication'],403);
}
$conf=__DIR__.'/mx_config.json';
if (is_link($conf)||!is_file($conf)||($raw=@file_get_contents($conf,false,null,0,20001))===false||strlen($raw)>20000) {
    jout(['error'=>'World unavailable'],503);
}
try {$c=json_decode($raw,true,32,JSON_THROW_ON_ERROR);}
catch (Throwable $e) {jout(['error'=>'World unavailable'],503);}
unset($raw);
$key=$c['upload_key']??null;
$provided=$_SERVER['HTTP_X_UPLOAD_KEY'];
if (!is_string($key)||strlen($key)<16||$key==='CHANGE-ME'||!is_string($provided)||!hash_equals($key,$provided)) {
    jout(['error'=>'forbidden'],403);
}
unset($key,$provided);
$data=__DIR__.'/data';$root=$data.'/world-zoom-v1';$pointer=$root.'/manifest-live-v1.json';
if(is_link($data)||is_link($root)||is_link($pointer)||!is_file($pointer)||!is_readable($pointer)) {
    jout(['error'=>'World pointer unavailable'],409);
}
if ($operation==='world_status') {
    jout(['ok'=>true,'namespace'=>'world-zoom-v1','writable'=>false,'manifest_sha256'=>hash_file('sha256',$pointer)]);
}
/* No configuration change or restart can enable write operations until the
   authenticated account-quota reader and canary have both been deployed. */
jout(['error'=>'World writer disabled pending quota canary'],409);
