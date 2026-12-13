<?php
declare(strict_types=1);
if (PHP_SAPI !== 'cli') {
    http_response_code(404);
    exit;
}
require dirname(__DIR__).'/host/seasonal_pair_guard.php';
if ($argc !== 6) {
    exit(2);
}
$result=MetStatSeasonalPairGuard::apply(
    $argv[1], $argv[1].'.release.lock', $argv[2], stream_get_contents(STDIN),
    $argv[3]==='-'?null:$argv[3], $argv[4]==='-'?null:$argv[4], (int)$argv[5]
);
echo json_encode($result,JSON_THROW_ON_ERROR),PHP_EOL;
