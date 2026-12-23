"""GitHub entry point. Explicit publish or truly offline fixture; no implicit network."""
import argparse,json,os,sys
from pathlib import Path
from urllib.parse import urlsplit
from rrqpe_ingest import main
from rrqpe_public_verify import PublicAccessBlocked

def publish_url(raw):
    p=urlsplit(raw)
    if p.scheme!='https' or p.netloc!='wtafkik.ir' or p.path.rstrip('/')!='/online' or p.query or p.fragment:
        raise ValueError('unexpected RRQPE publication target')
    return 'https://wtafkik.ir/online'

def cli(argv=None, run=main):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--publish', action='store_true', required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args(argv)
    report={}
    code=1
    try:
        if not os.environ.get('RRQPE_UPLOAD_KEY'):
            report['status']='publication_key_missing'
        else:
            dest=publish_url(os.environ.get('RRQPE_PUBLISH_URL',''))
            run(['--out',str(args.out),'--frames','12','--steps','6','--host',dest],report)
            code=0 if report.get('status') in ('already_public','verified') and report.get('public_verified') else 1
    except PublicAccessBlocked:
        report['status']='public_access_blocked'
    except (Exception,SystemExit) as e:
        report.update(at=report.get('status'),status='unverified',error_class=type(e).__name__)
    print(json.dumps(report,sort_keys=True))
    return code

if __name__=='__main__': sys.exit(cli())
