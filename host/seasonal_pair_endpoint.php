<?php
declare(strict_types=1);

require_once __DIR__.'/seasonal_pair_guard.php';

/** Route adapter. The existing uploader still owns authentication and body limits. */
final class MetStatSeasonalPairEndpoint
{
    public const ACTION = 'sfc_pair_v1';
    public const CONTRACT = 'seasonal-pair-cas-v1';

    public static function response(
        string $dir, string $lockPath, string $method, array $query, array $server,
        bool $authorized, callable $readLimitedBody, ?int $now = null
    ): ?array {
        if (($query['a'] ?? null) !== self::ACTION) {
            return null;
        }
        if ($method === 'GET' && ($query['capability'] ?? null) === '1' && !isset($query['name'])) {
            // This advertises the contract, not configuration data or write access.
            return ['status'=>200, 'ok'=>true, 'contract'=>self::CONTRACT];
        }
        if ($method !== 'POST') {
            return ['status'=>405, 'ok'=>false, 'code'=>'invalid-method'];
        }
        if (!$authorized) {
            return ['status'=>403, 'ok'=>false, 'code'=>'denied'];
        }
        $name=$query['name'] ?? null;
        if (!is_string($name) || !MetStatSeasonalPairGuard::handles($name)) {
            return ['status'=>400, 'ok'=>false, 'code'=>'invalid-scope'];
        }
        $match=$server['HTTP_IF_MATCH'] ?? null;
        $none=$server['HTTP_IF_NONE_MATCH'] ?? null;
        if (($match!==null && !is_string($match)) || ($none!==null && !is_string($none))) {
            return ['status'=>400, 'ok'=>false, 'code'=>'invalid-condition'];
        }
        $body=$readLimitedBody($name===MetStatSeasonalPairGuard::POINTER ? 12000 : 10*1024*1024);
        if (!is_string($body)) {
            return ['status'=>413, 'ok'=>false, 'code'=>'invalid-size'];
        }
        return MetStatSeasonalPairGuard::apply($dir, $lockPath, $name, $body, $match, $none, $now)
            + ['contract'=>self::CONTRACT];
    }
}
