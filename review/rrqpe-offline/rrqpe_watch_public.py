"""Read-only external check. Run outside of the publisher host."""
from datetime import datetime,timedelta,timezone
import json,sys
from rrqpe_public_verify import check,public

def health(now,read_manifest=public,confirm=check):
    try:
        row=read_manifest()
        t=row[0]
        if t>now: return {'status':'invalid_future_observation','public_observed':t.isoformat()}
        minutes=round((now-t).total_seconds()/60,1)
        data={'public_observed':t.isoformat(),'age_minutes':minutes}
        if now-t>timedelta(minutes=45):return dict(data,status='stale')
        confirm(row,None,now)
        return dict(data,status='healthy')
    except (ValueError,OSError,KeyError,TypeError) as ex:
        return {'status':'public_unverified','error_class':type(ex).__name__}

if __name__=='__main__':
    out=health(datetime.now(timezone.utc))
    print(json.dumps(out))
    sys.exit(0 if out['status']=='healthy' else 1)
