<?php
declare(strict_types=1);
$path=__DIR__.'/candidate-reviewed.php';
$source=file_get_contents($path);
$a=strpos($source,'function ms_jmag_required_rain_missing(');
$b=strpos($source,'function ms_world_release(): void {',$a);
eval(substr($source,$a,$b-$a));
use DateTimeImmutable as D;
function ok($value,string $msg): void {
    if (!$value) throw new RuntimeException($msg);
}
function make(D $d,int $n): array {
    $r=[];
    foreach (['p6'=>6,'p24'=>24,'pacc'=>6] as $key=>$start)
        for ($i=$start;$i<=$n;$i+=6)
            $r['world/'.$key.'_'.$d->modify('+'.$i.' hours')->format('YmdH').'.webp']=str_repeat('a',64);
    return $r;
}
$tests=0;
foreach (['aifsw'=>360,'aigfsw'=>384,'arpegew'=>102,'jmag'=>264] as $m=>$end) {
    foreach ([0,6,12,18] as $cycle) {
        $d=(new D('2026-12-08 00:00:00 UTC'))->setTime($cycle,0);
        $e=$m==='jmag'&&in_array($cycle,[6,18])?132:$end;
        $full=make($d,$e);
        ok(ms_world_reviewed_required($m,$d,$full)===[],'valid '.$m.' '.$cycle);$tests++;
        $last='world/pacc_'.$d->modify('+'.$e.' hours')->format('YmdH').'.webp';
        unset($full[$last]);
        ok(ms_world_reviewed_required($m,$d,$full)===[$last],'missing last '.$m.' '.$cycle);$tests++;
        ok(count(ms_world_reviewed_required($m,$d,make($d,24)))>0,'first-day cannot pass '.$m.' '.$cycle);$tests++;
    }
    ok(ms_world_has_full_review($m,['verified_full_world_rain'=>true])===($m!=='jmag'),'flag scope '.$m);$tests++;
    ok(ms_world_has_full_review($m,[])===false,'legacy scope '.$m);$tests++;
}
ok(ms_world_reviewed_full_horizon('gfs')===null,'control excluded');$tests++;
echo $tests." guard checks passed\n";
