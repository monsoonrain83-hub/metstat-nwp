<?php
declare(strict_types=1);
require __DIR__.'/jma-required-windows.php';

function check(bool $truth,string $message): void {
    if (!$truth) throw new RuntimeException($message);
}
foreach (['00'=>129,'06'=>63,'12'=>129,'18'=>63] as $hour=>$n) {
    $time=new DateTimeImmutable('2026-12-08T'.$hour.':00:00Z');
    $all=ms_jmag_required_rain_missing($time,[]);
    check(count($all)===$n,"incorrect expected count for $hour");
    check(count(array_unique($all))===$n,"duplicate frame in publication contract for $hour");
    $plan=array_fill_keys($all,str_repeat('a',64));
    check(ms_jmag_required_rain_missing($time,$plan)===[],"exact cycle did not pass for $hour");
    $deleted=$all[count($all)-1];
    unset($plan[$deleted]);
    $plan[str_replace('world/','iran/',$deleted)]=str_repeat('a',64);
    $plan['world/t2m_'.$time->format('YmdH').'.webp']=str_repeat('a',64);
    $wrongTime=str_replace(substr($deleted,-15,10),$time->format('YmdH'),$deleted);
    $plan[$wrongTime]=str_repeat('a',64);
    check(ms_jmag_required_rain_missing($time,$plan)===[$deleted],"wrong date, place or product hid missing map for $hour");
    echo "$hour Z: $n rain windows, exact accepted, incorrect replacements rejected\n";
}
