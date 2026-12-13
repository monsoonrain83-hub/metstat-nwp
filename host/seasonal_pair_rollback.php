<?php
declare(strict_types=1);

/** Run from the approved private ops location, never as an HTTP endpoint. */
if (PHP_SAPI!=='cli') {
    http_response_code(404);
    exit;
}
require __DIR__.'/seasonal_pair_guard.php';

if (!in_array($argc,[4,5],true) || ($argc===5 && $argv[4]!=='--commit')) {
    fwrite(STDERR,"usage: php seasonal_pair_rollback.php STORE_DIR PRIVATE_LOCK CURRENT_POINTER_SHA256 [--commit]\n");
    exit(2);
}
$p=MetStatSeasonalPairGuard::rollback($argv[1],$argv[2],$argv[3],$argc===5);
echo json_encode($p,JSON_THROW_ON_ERROR),PHP_EOL;
exit($p['ok']?0:1);
