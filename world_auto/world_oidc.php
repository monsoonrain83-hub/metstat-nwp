<?php
declare(strict_types=1);
/* World gate verification. No file writes. The caller controls which workflows may write. */
const WO_ISSUER='https://token.actions.githubusercontent.com';
const WO_AUDIENCE='https://wtafkik.ir/online/world-auto-publish.php';
const WO_REPO='monsoonrain83-hub/metstat-nwp';
const WO_REPO_ID='1423665624';
function wo_decode(string $s): string {
    if ($s===''||!preg_match('/^[A-Za-z0-9_-]+$/D',$s)) throw new InvalidArgumentException('base64url');
    $x=base64_decode(strtr($s,'-_','+/').str_repeat('=',(4-strlen($s)%4)%4),true);
    if ($x===false||rtrim(strtr(base64_encode($x),'+/','-_'),'=')!==$s) throw new InvalidArgumentException('base64url encoding');
    return $x;
}
function wo_tlv(int $tag,string $v): string {
    $n=strlen($v);$length=$n<128?chr($n):null;
    if($length===null){$l=ltrim(pack('N',$n),"\0");$length=chr(0x80|strlen($l)).$l;}
    return chr($tag).$length.$v;
}
function wo_pem(array $j): string {
    $n=wo_decode($j['n']??'');$e=wo_decode($j['e']??'');
    if(strlen($n)<256||strlen($n)>512||$e!=="\x01\x00\x01") throw new InvalidArgumentException('RSA parameters');
    $int=static fn(string $x):string=>wo_tlv(2,(ord($x[0])>=128?"\0":"").$x);
    $rsa=wo_tlv(0x30,$int($n).$int($e));
    $seq=wo_tlv(0x30,hex2bin('300d06092a864886f70d0101010500').wo_tlv(3,"\0".$rsa));
    return "-----BEGIN PUBLIC KEY-----\n".chunk_split(base64_encode($seq),64,"\n")."-----END PUBLIC KEY-----\n";
}
function wo_claim_scope(array $p,int $clock,bool $readonly): bool {
    foreach (['exp','iat','nbf'] as $k) if(!is_int($p[$k]??null))return false;
    if ($p['exp']<=$clock||$p['nbf']>$clock+30||$p['iat']>$clock+30||$p['iat']<$clock-600||
        $p['exp']-$p['iat']>600||$p['nbf']>$p['exp'])return false;
    if (($p['iss']??null)!==WO_ISSUER||($p['aud']??null)!==WO_AUDIENCE||($p['repository']??null)!==WO_REPO||
        ($p['repository_id']??null)!==WO_REPO_ID||($p['runner_environment']??null)!=='github-hosted')return false;
    $ref=$p['ref']??null;
    $path=$p['workflow_ref']??null;
    $event=$p['event_name']??null;
    if($ref==='refs/heads/main'&&$path===WO_REPO.'/.github/workflows/nwp-watchdog.yml@'.$ref&&
       in_array($event,['schedule','workflow_dispatch'],true))return true;
    return $readonly&&$ref==='refs/heads/feature/world-parameters-20261216'&&
           $path===WO_REPO.'/.github/workflows/world-host-oidc.yml@'.$ref&&$event==='push';
}
function wo_verify(string $token,array $jwks,int $clock,bool $readonly): bool {
    if(strlen($token)>16000||!function_exists('openssl_verify'))return false;
    $parts=explode('.',$token);
    if(count($parts)!==3)return false;
    try {
      [$h,$p,$sig]=$parts;
      $header=json_decode(wo_decode($h),true,10,JSON_THROW_ON_ERROR);
      $payload=json_decode(wo_decode($p),true,16,JSON_THROW_ON_ERROR);
      if(($header['alg']??null)!=='RS256'||!is_string($header['kid']??null)||strlen($header['kid'])>100||
         isset($header['jku'])||isset($header['x5u'])||!wo_claim_scope($payload,$clock,$readonly))return false;
      $keys=array_values(array_filter($jwks['keys']??[],static fn($k):bool=>is_array($k)&&
          ($k['kid']??null)===$header['kid']&&($k['kty']??null)==='RSA'&&
          in_array($k['alg']??'RS256',['RS256'],true)&&in_array($k['use']??'sig',['sig'],true)));
      if(count($keys)!==1)return false;
      return openssl_verify($h.'.'.$p,wo_decode($sig),wo_pem($keys[0]),OPENSSL_ALGO_SHA256)===1;
    }catch(Throwable $e){return false;}
}
