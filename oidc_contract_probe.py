"""Read-only issuer diagnostics. No release, no token output."""
import os,json,base64,time,urllib.request,urllib.parse
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
def main():
    opener=urllib.request.build_opener(NoRedirect())
    url=os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    u=urllib.parse.urlsplit(url)
    if u.scheme!='https' or not u.hostname or not u.hostname.endswith('.actions.githubusercontent.com') or u.username or u.password:
        raise ValueError('unexpected issuer endpoint')
    params=urllib.parse.parse_qsl(u.query,keep_blank_values=True)
    params=[(k,v) for k,v in params if k!='audience']+[('audience','metstat-aifs-diagnostic')]
    url=urllib.parse.urlunsplit((u.scheme,u.netloc,u.path,urllib.parse.urlencode(params),''))
    req=urllib.request.Request(url,headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    with opener.open(req,timeout=20) as r:token=json.loads(r.read(32768))['value']
    head,claims,_=token.split('.')
    decode=lambda x:json.loads(base64.urlsafe_b64decode(x+'='*(-len(x)%4)))
    h,c=decode(head),decode(claims)
    repo='monsoonrain83-hub/metstat-nwp'
    expected={'iss':'https://token.actions.githubusercontent.com','aud':'metstat-aifs-diagnostic',
              'repository':repo,'repository_id':'1423665624','repository_owner_id':'325541424',
              'ref':'refs/heads/main','workflow_ref':repo+'/.github/workflows/aifs-reviewed-production.yml@refs/heads/main',
              'runner_environment':'github-hosted'}
    mismatches=[k for k,v in expected.items() if c.get(k)!=v]
    # Never disclose values of identity claims. Only booleans and durations.
    now=int(time.time())
    print(json.dumps({'oidc_claim_mismatches':mismatches,'alg_rs256':h.get('alg')=='RS256',
          'worker_ref_matches_sha':c.get('job_workflow_ref')==repo+'/.github/workflows/aifs-reviewed-worker.yml@'+str(c.get('job_workflow_sha')),
          'event_matches':c.get('event_name')==os.environ.get('GITHUB_EVENT_NAME'),
          'ttl_seconds':c.get('exp',0)-c.get('iat',0),'issued_age_seconds':now-c.get('iat',0),
          'nbf_delta_seconds':c.get('nbf',0)-c.get('iat',0)}))
    # Host issuer probe is optional on older versions; same authenticated route.
    req=urllib.request.Request('https://wtafkik.ir/online/nwp_world_release.php?a=ping&probe=oidc',data=b'',
                              headers={'X-Upload-Key':os.environ['MX_KEY']},method='POST')
    with opener.open(req,timeout=30) as r:d=json.loads(r.read(65536))
    print(json.dumps({'host_issuer_probe':d.get('issuer_probe','not_installed'),'host_policy_diagnostics':d.get('policy_diagnostics',False)}))
if __name__=='__main__':main()
