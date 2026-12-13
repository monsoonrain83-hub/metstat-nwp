<?php
declare(strict_types=1);
if (PHP_SAPI!=='cli' || $argc!==5) {
    exit(2);
}
require dirname(__DIR__).'/host/seasonal_pair_guard.php';
$res=MetStatSeasonalPairGuard::rollback(
    $argv[1],$argv[1].'.release.lock',$argv[2],$argv[3]==='commit',(int)$argv[4]
);
echo json_encode($res,JSON_THROW_ON_ERROR),PHP_EOL;
