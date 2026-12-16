<?php
declare(strict_types=1);
/* Scoped World handler; called by the existing authenticated NWP dispatcher.
 * Disabled unless the owner enables world_automatic after the staged readback.
 * No regional dispatch, cleanup, arbitrary path, or execution is exposed here.
 */
const WW_MODELS = ['ecmwf', 'gfs'];
const WW_PARAMS = ['p6','sfc','t2m','w200','w250','w300','w500','z500','z700','z850','thk1000'];
const WW_GEOM = ['projection'=>'EPSG:4326 equirectangular','bbox'=>[-180,-90,180,90],'size'=>[2880,1440]];
function ww_window(string $m, string $run): array {
    if (!in_array($m,WW_MODELS,true) || !preg_match('/^20[0-9]{6}(00|06|12|18)$/D',$run)) throw new InvalidArgumentException('identity');
    $t=DateTimeImmutable::createFromFormat('!YmdH',$run,new DateTimeZone('UTC'));
    if ($t===false || $t->format('YmdH')!==$run) throw new InvalidArgumentException('date');
    return [$t,$m==='gfs'?384:(in_array($t->format('H'),['06','18'],true)?144:360)];
}
function ww_entry(array $e,string $model): array {
    if (($e['resolutionDegrees']??null)!==0.25 || !is_array($e['frames']??null) || count($e['frames'])>650 || $e['frames']===[]) throw new InvalidArgumentException('series');
    [$t,$max]=ww_window($model,(string)($e['run']??''));
    $map=[];$by=[];
    foreach ($e['frames'] as $f) {
        $p=$f['p']??null;$s=$f['s']??null;$digest=$f['digest']??null;
        if (!in_array($p,WW_PARAMS,true)||!is_int($s)||$s<6||$s>$max||$s%6!==0||!is_string($digest)||!preg_match('/^[a-f0-9]{64}$/D',$digest)||isset($by[$s][$p])) throw new InvalidArgumentException('frame');
        $by[$s][$p]=true;$v=$t->modify("+$s hours")->format('YmdH');
        $map["{$p}_{$v}.webp"]=$digest;
    }
    ksort($by);$levels=array_keys($by);
    if ($levels!==range(6,max($levels),6)) throw new InvalidArgumentException('gap');
    $ps=array_keys($by[6]);sort($ps);
    foreach ($by as $keys) {$k=array_keys($keys);sort($k);if($k!==$ps)throw new InvalidArgumentException('partial products');}
    return [$map,$ps,max($levels),$max,$t];
}
function ww_transition(array $old,array $new,string $model,int $clock): array {
    foreach ([$old,$new] as $b) {
        if (($b['schema']??null)!==1||($b['region']??null)!=='world'||($b['geometry']??null)!=WW_GEOM||!is_array($b['models']??null)||count($b['models'])!==2||!isset($b['models']['gfs'],$b['models']['ecmwf'])) throw new InvalidArgumentException('World shape');
    }
    if (!in_array($model,WW_MODELS,true)) throw new InvalidArgumentException('model');
    $other=$model==='gfs'?'ecmwf':'gfs';
    $current=$old['models'][$model];$candidate=$new['models'][$model];
    $topOld=$old;$topNew=$new;unset($topOld['models'],$topNew['models']);
    if ($topOld!==$topNew||$new['models'][$other]!==$old['models'][$other]||($candidate['run']??'')<=($current['run']??''))throw new InvalidArgumentException('scope or chronology');
    $prev=$current;unset($prev['previous']);
    if ($prev!==($candidate['previous']??null))throw new InvalidArgumentException('archive preservation');
    [, $beforeProducts,$beforeHorizon]=ww_entry($current,$model);
    [$files,$afterProducts,$afterHorizon,$max,$date]=ww_entry($candidate,$model);
    if ($date->getTimestamp()>$clock||$clock-$date->getTimestamp()>43200||array_diff($beforeProducts,$afterProducts)||$afterHorizon<min($beforeHorizon,$max))throw new InvalidArgumentException('fresh coverage');
    return $files;
}
function ww_atomic(string $file,string $bytes,string $mode='public'):void {
    $tmp=tempnam(dirname($file),'.world-stage-');
    if ($tmp===false)throw new RuntimeException('stage allocation');
    try {
        if(file_put_contents($tmp,$bytes)!==strlen($bytes)||!chmod($tmp,$mode==='public'?0644:0600)||!rename($tmp,$file))throw new RuntimeException('atomic replacement');
    } finally { if(is_file($tmp))@unlink($tmp); }
}
function ww_dispatch(string $a,string $DATA,array $C):void {
    if (($C['world_automatic']??false)!==true) jout(['error'=>'World disabled'],409);
    $root="$DATA/world-zoom-v1";$live="$root/manifest-live-v1.json";
    if(!is_file($live)||!is_readable($live)||!is_file("$root/.world-capacity-approved"))jout(['error'=>'World preflight required'],409);
    $lock=fopen("$root/.world.lock",'c');
    if ($lock===false||!flock($lock,LOCK_EX|LOCK_NB))jout(['error'=>'World writer busy'],409);
    try {
        $body=$a==='world_put'?$_POST:(json_decode((string)file_get_contents('php://input',false,null,0,200001),true)?:[]);
        $oldRaw=file_get_contents($live,false,null,0,200001);
        if($oldRaw===false || strlen($oldRaw)>200000)throw new RuntimeException('invalid pointer');
        $old=json_decode($oldRaw,true,32,JSON_THROW_ON_ERROR);
        if(!hash_equals(hash('sha256',$oldRaw),(string)($body['expected']??'')))jout(['error'=>'World pointer changed'],409);
        $model=(string)($body['model']??'');$run=(string)($body['run']??'');
        [$t,$cap]=ww_window($model,$run);$now=time();$dir="$root/$model/$run";
        if ($a==='world_revert') {
            $ret="$root/.world-rollback.json";
            $prior=is_file($ret)?file_get_contents($ret,false,null,0,200001):false;
            if($prior===false||strlen($prior)>200000||!hash_equals(hash('sha256',$prior),(string)($body['restore']??'')))jout(['error'=>'rollback identity'],409);
            $before=json_decode($prior,true,32,JSON_THROW_ON_ERROR);
            ww_transition($before,$old,$model,$t->getTimestamp());
            if($old['models'][$model]['run']!==$run)jout(['error'=>'rollback scope'],409);
            ww_atomic($live,$prior);jout(['ok'=>true,'sha256'=>hash('sha256',$prior)]);
        }
        if($t->getTimestamp()>$now||$now-$t->getTimestamp()>43200||$run<=($old['models'][$model]['run']??''))jout(['error'=>'not a new eligible run'],409);
        if($a==='world_put') {
            $f=(string)($body['file']??'');$p=(string)($body['product']??'');$leadRaw=(string)($body['lead']??'');$s=(int)$leadRaw;
            if(!in_array($p,WW_PARAMS,true)||$leadRaw!==(string)$s||!($s>=6&&$s<=$cap&&$s%6===0)||$f!==$p.'_'.$t->modify("+$s hours")->format('YmdH').'.webp')jout(['error'=>'frame identity'],400);
            $tmp=(string)($_FILES['f']['tmp_name']??'');if(!is_uploaded_file($tmp))jout(['error'=>'missing uploaded file'],400);
            $n=filesize($tmp);if($n===false||$n<100||$n>6291456)jout(['error'=>'size'],400);
            $info=@getimagesize($tmp);
            if(!$info||$info[0]!==2880||$info[1]!==1440||($info['mime']??'')!=='image/webp')jout(['error'=>'World geometry'],400);
            $bytes=file_get_contents($tmp);$sha=hash('sha256',$bytes);
            if(!hash_equals($sha,(string)($body['sha256']??'')))jout(['error'=>'digest'],400);
            if (disk_free_space($root)<4294967296+$n)jout(['error'=>'filesystem reserve'],507);
            foreach ([$root."/$model",$dir] as $folder) {
                if (is_link($folder) || (!is_dir($folder)&&!mkdir($folder,0755)))throw new RuntimeException('World directory');
            }
            if(is_link("$dir/$f")||(is_file("$dir/$f")&&!hash_equals($sha,hash_file('sha256',"$dir/$f"))))jout(['error'=>'immutable map path'],409);
            if(!is_file("$dir/$f"))ww_atomic("$dir/$f",$bytes);
            jout(['ok'=>true,'sha256'=>$sha]);
        }
        $nextRaw=(string)($body['manifest']??'');
        if($a!=='world_commit'||strlen($nextRaw)>180000)jout(['error'=>'invalid World commit'],400);
        $new=json_decode($nextRaw,true,32,JSON_THROW_ON_ERROR);
        if(($new['models'][$model]['run']??null)!==$run)jout(['error'=>'wrong World run'],400);
        $maps=ww_transition($old,$new,$model,$now);
        foreach($maps as $name=>$sha) {
            $path="$dir/$name";
            if(is_link($dir)||is_link($path)||!is_file($path)||!hash_equals($sha,hash_file('sha256',$path)))jout(['error'=>'unverified staged file'],409);
        }
        ww_atomic("$root/.world-rollback.json",$oldRaw,'private');
        ww_atomic($live,$nextRaw);
        jout(['ok'=>true,'sha256'=>hash('sha256',$nextRaw)]);
    } catch(InvalidArgumentException|JsonException $e) {jout(['error'=>'invalid World contract'],400);}
      catch(Throwable $e) {jout(['error'=>'World storage operation'],500);}
}
