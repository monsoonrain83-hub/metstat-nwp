<?php
declare(strict_types=1);

/**
 * Storage contract for the existing authenticated seasonal uploader.
 * This library has no request entry point or authentication of its own.
 * Only the versioned monthly forecast pair and pointer may call this code.
 */
final class MetStatSeasonalPairGuard
{
    public const POINTER = 'sfc_persian_overlap_v1.json';
    public const METHOD = 'persian-calendar-overlap-v1';
    private const PARAMS = ['prcp', 'tmean'];
    private const PACK_CAP = 10 * 1024 * 1024;
    private const INDEX_CAP = 12000;
    private const BACKUP_CAP = 17000;

    public static function handles(string $name): bool
    {
        return $name === self::POINTER || str_starts_with($name, 'sfcov1_');
    }

    private static function respond(int $status, string $code, array $more = []): array
    {
        return ['status' => $status, 'ok' => $status === 200, 'code' => $code] + $more;
    }

    private static function stamp(mixed $stamp): ?int
    {
        if (!is_string($stamp) || !preg_match('/^\d{4}-\d{2}-\d{2}T\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|\+00:00)$/D', $stamp)) {
            return null;
        }
        try {
            $d = new DateTimeImmutable($stamp);
            $e = DateTimeImmutable::getLastErrors();
            return ($e && ($e['warning_count'] || $e['error_count'])) ? null : ($d->getTimestamp()*1000000+(int)$d->format('u'));
        } catch (Exception) {
            return null;
        }
    }

    private static function object(string $bytes): ?array
    {
        try {
            $d = json_decode($bytes, true, 64, JSON_THROW_ON_ERROR);
            return is_array($d) && !array_is_list($d) ? $d : null;
        } catch (JsonException) {
            return null;
        }
    }

    private static function expect(?string $match, ?string $none): array
    {
        if ($match === null && $none === '*') {
            return ['create', null];
        }
        if ($none === null && is_string($match) &&
            preg_match('/^"([a-f0-9]{64})"$/D', $match, $m)) {
            return ['match', $m[1]];
        }
        return ['', null];
    }

    /** Accepts only simple regular files in a trusted directory. */
    private static function read(string $path, int $cap): ?string
    {
        clearstatcache(true, $path);
        if (is_link($path) || !is_file($path)) {
            return null;
        }
        $realSize = filesize($path);
        if ($realSize === false || $realSize < 1 || $realSize > $cap) {
            return null;
        }
        $raw = @file_get_contents($path, false, null, 0, $cap + 1);
        return is_string($raw) && strlen($raw) === $realSize ? $raw : null;
    }

    private static function durableWrite(string $path, string $bytes, int $mode=0644): bool
    {
        $tmp = tempnam(dirname($path), '.sfc-next-');
        if ($tmp === false) {
            return false;
        }
        try {
            $stream = @fopen($tmp, 'wb');
            if ($stream === false) {
                return false;
            }
            try {
                $result = fwrite($stream, $bytes) === strlen($bytes) && fflush($stream)
                    && (!function_exists('fsync') || fsync($stream));
            } finally {
                fclose($stream);
            }
            return $result && chmod($tmp, $mode) && rename($tmp, $path);
        } finally {
            if (is_file($tmp)) {
                @unlink($tmp);
            }
        }
    }

    private static function packMeta(string $raw, string $par): ?array
    {
        $p=self::object($raw);
        if ($p === null || ($p['ver'] ?? null) !== 3 || ($p['input_method'] ?? null) !== self::METHOD ||
            ($p['par'] ?? null) !== $par || !is_int($p['tNow'] ?? null) || $p['tNow']<0 || $p['tNow']>10000 || !is_array($p['T'] ?? null) ||
            !array_is_list($p['T']) || count($p['T']) !== 5) {
            return null;
        }
        $issued=self::stamp($p['issued'] ?? null);
        $built=self::stamp($p['built'] ?? null);
        if ($issued === null || $built === null || $issued > $built) {
            return null;
        }
        $months=[];
        foreach ($p['T'] as $i=>$row) {
            if (!is_array($row) || !is_int($row['t'] ?? null) || !is_array($row['pts'] ?? null) ||
                !array_is_list($row['pts']) || count($row['pts']) < 5) {
                return null;
            }
            $months[]=$row['t'];
        }
        if ($months[0] < $p['tNow'] || $months[0] > $p['tNow']+1 || $months !== range($months[0],$months[0]+4)) {
            return null;
        }
        return ['issued'=>$issued,'built'=>$built,'months'=>$months,'t_now'=>$p['tNow']];
    }

    private static function verifyPointer(string $dir,string $raw,int $now,bool $fresh): ?array
    {
        $m=self::object($raw);
        if ($m === null || ($m['version'] ?? null)!==1 || ($m['input_method'] ?? null)!==self::METHOD ||
            !is_int($m['t_now'] ?? null) || !is_array($m['months'] ?? null) ||
            !is_array($m['packs'] ?? null) || count($m['packs'])!==2) {
            return null;
        }
        $issued=self::stamp($m['issued'] ?? null);
        if ($issued===null) {
            return null;
        }
        $builds=[];
        foreach (self::PARAMS as $par) {
            $f=$m['packs'][$par] ?? null;
            if (!is_array($f) || !is_string($f['sha256'] ?? null) ||
                !preg_match('/^[a-f0-9]{64}$/D',$f['sha256']) ||
                ($f['name'] ?? null)!=='sfcov1_'.$par.'_'.substr($f['sha256'],0,20).'.json' ||
                !is_int($f['bytes'] ?? null) || $f['bytes']<1 || $f['bytes']>self::PACK_CAP) {
                return null;
            }
            $data=self::read($dir.'/'.$f['name'],self::PACK_CAP);
            if ($data===null || strlen($data)!==$f['bytes'] || !hash_equals($f['sha256'],hash('sha256',$data))) {
                return null;
            }
            $meta=self::packMeta($data,$par);
            if ($meta===null || $meta['issued']!==$issued || $meta['months']!==$m['months'] ||
                $meta['t_now']!==$m['t_now'] ||
                ($fresh && ($meta['built']<($now-40*3600)*1000000 || $meta['built']>($now+300)*1000000))) {
                return null;
            }
            $builds[$par]=$meta['built'];
        }
        return ['issued'=>$issued,'builds'=>$builds];
    }

    /** Identity is independent of JSON formatting of the public pointer. */
    private static function identity(string $raw): ?string
    {
        $m=self::object($raw);
        $parts=[];
        foreach (self::PARAMS as $par) {
            $sha=$m['packs'][$par]['sha256'] ?? null;
            if (!is_string($sha) || !preg_match('/^[a-f0-9]{64}$/D',$sha)) {
                return null;
            }
            $parts[]=$sha;
        }
        return hash('sha256',implode(':',$parts));
    }

    /** Names are composed only of the private trusted lock directory and validated digests. */
    private static function protectedDir(string $dir,string $lockPath): ?string
    {
        $public=realpath($dir);
        $private=realpath(dirname($lockPath));
        return $public!==false && $private!==false && $public!==$private
            && !str_starts_with($private,$public.'/') && !is_link(dirname($lockPath))
            ? $private : null;
    }

    private static function acquire(string $lockPath): mixed
    {
        if (is_link($lockPath) || (file_exists($lockPath) && !is_file($lockPath))) {
            return false;
        }
        $lock=@fopen($lockPath,'c');
        if ($lock===false) {
            return false;
        }
        for ($i=0;$i<80;$i++) {
            if (flock($lock,LOCK_EX|LOCK_NB)) {
                return $lock;
            }
            usleep(25000);
        }
        fclose($lock);
        return false;
    }

    /**
     * Restore only the immediate previous pair captured by a verified publication.
     * CLI only. No HTTP route. Dry-run by default; an exact current pointer SHA is required.
     */
    public static function rollback(
        string $dir,string $lockPath,string $expectCurrent,bool $commit=false,?int $now=null
    ): array {
        $private=self::protectedDir($dir,$lockPath);
        if (PHP_SAPI!=='cli' || $private===null || is_link($dir)
            || !preg_match('/^[a-f0-9]{64}$/D',$expectCurrent)) {
            return self::respond(400,'invalid-rollback-scope');
        }
        $lock=self::acquire($lockPath);
        if ($lock===false) {
            return self::respond(503,'lock-unavailable-or-busy');
        }
        try {
            $p=$dir.'/'.self::POINTER;
            $old=self::read($p,self::INDEX_CAP);
            if ($old===null || !hash_equals($expectCurrent,hash('sha256',$old))) {
                return self::respond(412,'active-pointer-changed');
            }
            $badId=self::identity($old);
            $backup=$private.'/seasonal-previous-'.$expectCurrent.'.json';
            $raw=self::read($backup,self::BACKUP_CAP);
            $record=$raw===null ? null : self::object($raw);
            $encoded=$record['predecessor_b64'] ?? null;
            $digest=$record['predecessor_sha256'] ?? null;
            $prev=is_string($encoded) ? base64_decode($encoded,true) : false;
            if (!is_string($prev) || strlen($prev)>self::INDEX_CAP || !is_string($digest)
                || ($record['active_sha256'] ?? null)!==$expectCurrent
                || !hash_equals($digest,hash('sha256',$prev))) {
                return self::respond(409,'previous-pair-absent-invalid-or-expired');
            }
            $prevId=self::identity($prev);
            $now??=time();
            if ($badId===null || $prevId===null || $badId===$prevId
                || self::verifyPointer($dir,$prev,$now,true)===null
                || is_link($private.'/seasonal-rejected-'.$prevId.'.json')
                || file_exists($private.'/seasonal-rejected-'.$prevId.'.json')) {
                return self::respond(409,'previous-pair-absent-invalid-or-expired');
            }
            $receipt=['previous_sha256'=>hash('sha256',$prev),'rejected_pair'=>$badId];
            if (!$commit) {
                return self::respond(200,'rollback-verified-dry-run',$receipt);
            }
            $deny=$private.'/seasonal-rejected-'.$badId.'.json';
            if (is_link($deny) || (file_exists($deny)&&!is_file($deny))
                || !self::durableWrite($deny,json_encode($receipt,JSON_THROW_ON_ERROR),0600)) {
                return self::respond(507,'quarantine-failed');
            }
            if (!self::durableWrite($p,$prev)) {
                // Keep the exact bad pair quarantined; the operator may retry the same CAS.
                return self::respond(507,'rollback-write-failed');
            }
            return self::respond(200,'rolled-back',$receipt);
        } finally {
            flock($lock,LOCK_UN);
            fclose($lock);
        }
    }

    public static function apply(
        string $dir, string $lockPath, string $name, string $body,
        ?string $ifMatch, ?string $ifNone, ?int $now=null
    ): array {
        $private=self::protectedDir($dir,$lockPath);
        if (!self::handles($name) || $private===null || is_link($dir) || is_link($lockPath)) {
            return self::respond(400,'invalid-scope');
        }
        $isPointer = $name === self::POINTER;
        if (!$isPointer && !preg_match('/^sfcov1_(prcp|tmean)_([a-f0-9]{20})\.json$/D',$name,$asset)) {
            return self::respond(400,'invalid-pack-name');
        }
        $len=strlen($body);
        if ($len<10 || $len>($isPointer?self::INDEX_CAP:self::PACK_CAP)) {
            return self::respond(400,'invalid-size');
        }
        [$pre,$expected]=self::expect($ifMatch,$ifNone);
        if (($isPointer && $pre==='') || (!$isPointer && $pre!=='create')) {
            return self::respond(428,'precondition-required');
        }
        $digest=hash('sha256',$body);
        if (!$isPointer && (!hash_equals($asset[2],substr($digest,0,20)) || self::packMeta($body,$asset[1])===null)) {
            return self::respond(422,'invalid-pack');
        }
        $lock=self::acquire($lockPath);
        if ($lock===false) {
            return self::respond(503,'lock-unavailable-or-busy');
        }
        try {
            $p=$dir.'/'.$name;
            clearstatcache(true,$p);
            if (is_link($p) || (file_exists($p)&&!is_file($p))) {
                return self::respond(409,'unexpected-target');
            }
            $old=self::read($p,$isPointer?self::INDEX_CAP:self::PACK_CAP);
            if ($old===null && file_exists($p)) {
                return self::respond(409,'unreadable-existing-object');
            }
            if (!$isPointer && $old!==null) {
                return hash_equals(hash('sha256',$old),$digest)
                    ? self::respond(200,'identical-pack',['sha256'=>$digest,'bytes'=>$len])
                    : self::respond(412,'immutable-name-exists');
            }
            if ($isPointer && (
                ($pre==='create' && $old!==null) ||
                ($pre==='match' && ($old===null || !hash_equals($expected,hash('sha256',$old))))
            )) {
                return self::respond(412,'active-pointer-changed');
            }
            if ($isPointer) {
                $now??=time();
                $next=self::verifyPointer($dir,$body,$now,true);
                if ($next===null) {
                    return self::respond(422,'incomplete-or-invalid-pair');
                }
                $id=self::identity($body);
                $denied=$private.'/seasonal-rejected-'.$id.'.json';
                if ($id===null || file_exists($denied) || is_link($denied)) {
                    return self::respond(409,'quarantined-generation');
                }
                if ($old!==null) {
                    $current=self::verifyPointer($dir,$old,$now,false);
                    if ($current===null) {
                        return self::respond(409,'existing-pair-needs-review');
                    }
                    if ($next['issued']<$current['issued'] ||
                        ($next['issued']===$current['issued'] &&
                         ($next['builds']['prcp']<$current['builds']['prcp'] ||
                          $next['builds']['tmean']<$current['builds']['tmean']))) {
                        return self::respond(409,'generation-rollback');
                    }
                    if ($old===$body) {
                        return self::respond(200,'identical-pointer',['sha256'=>$digest,'bytes'=>$len]);
                    }
                    $backup=$private.'/seasonal-previous-'.$digest.'.json';
                    $record=json_encode([
                        'active_sha256'=>$digest,
                        'predecessor_sha256'=>hash('sha256',$old),
                        'predecessor_b64'=>base64_encode($old)
                    ],JSON_THROW_ON_ERROR|JSON_UNESCAPED_SLASHES);
                    if (is_link($backup) || (file_exists($backup) && !is_file($backup))
                        || strlen($record)>self::BACKUP_CAP || !self::durableWrite($backup,$record,0600)) {
                        return self::respond(507,'predecessor-backup-failed');
                    }
                }
            }
            if (!self::durableWrite($p,$body)) {
                return self::respond(507,'write-failed');
            }
            return self::respond(200,'stored',['sha256'=>$digest,'bytes'=>$len]);
        } finally {
            flock($lock,LOCK_UN);
            fclose($lock);
        }
    }
}
