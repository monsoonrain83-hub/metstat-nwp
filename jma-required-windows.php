<?php
// A JMA cycle is not complete merely because the approval listed a small batch.
function ms_jmag_required_rain_missing(DateTimeImmutable $init, array $frames): array {
    $horizon=in_array((int)$init->format('H'),[0,12],true)?264:132;
    $needed=[];
    foreach (['p6'=>6,'pacc'=>6,'p24'=>24] as $product=>$start) {
        for ($h=$start;$h<=$horizon;$h+=6) {
            $valid=$init->add(new DateInterval('PT'.$h.'H'))->format('YmdH');
            $f='world/'.$product.'_'.$valid.'.webp';
            if (!isset($frames[$f])) $needed[]=$f;
        }
    }
    return $needed;
}

