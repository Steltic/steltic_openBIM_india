"""Verify that each HR engineering decision describes the handoff actually issued."""
from pathlib import Path
import argparse
import json

from steltic_openbim_india.model import load, verify_source_files


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',type=Path,default=Path(__file__).resolve().parent)
    parser.add_argument('--refresh',type=int,action='append',default=[],metavar='CASE_NUMBER')
    parser.add_argument('--native',action='append',default=[],metavar='CASE_NUMBER=JOB_DIRECTORY')
    parser.add_argument('--source',action='append',default=[],metavar='CASE_NUMBER=HANDOFF_DIRECTORY')
    args=parser.parse_args()
    def roots(entries):
        directories={}
        for value in entries:
            number,path=value.split('=',1)
            directories[int(number)]=Path(path)
        return directories
    natives,sources=roots(args.native),roots(args.source)
    path=args.directory/'coordination-reissue.json'
    register=json.loads(path.read_bytes())
    expected=[f'IN_Ex{n}' for n in range(1,22)]
    if [c['case'] for c in register['cases']]!=expected:
        raise ValueError('The register must cover India HR examples 1 through 21 in order')
    for number,row in enumerate(register['cases'],1):
        folder=sources.get(number,args.directory/row['case'])
        candidates=list(folder.glob('handoff.json*'))
        if len(candidates)!=1:
            raise ValueError(f"{folder} must contain one plain or compressed handoff")
        source,digest=load(candidates[0])
        files=source['source_evidence']['files']
        if number in natives:
            verify_source_files(source,natives[number])
        evidence=json.loads((folder/'evidence.json').read_bytes())
        if evidence['handoff_sha256']!=digest or evidence['source_evidence']['files']!=files:
            raise ValueError(f"{row['case']} portable evidence differs from its handoff")
        actual=dict(issued_handoff_sha256=digest,native_fingerprints_verified=len(files),
                    native_status=source['source_evidence']['native_status'],member_count=len(source['members']),
                    joint_count=len(source['connections']))
        if number in args.refresh:
            if number not in natives:
                raise ValueError(f'Provide --native {number}=JOB_DIRECTORY to verify the refreshed native source')
            row.update(actual)
        for key,value in actual.items():
            if row[key]!=value:
                raise ValueError(f"{row['case']} register mismatch for {key}: {row[key]} != {value}")
    if args.refresh:
        path.write_text(json.dumps(register,indent=2,ensure_ascii=False)+'\n',encoding='utf-8',newline='\n')
    print(f"{len(expected)} HR handoffs agree with the register and portable evidence")


if __name__=='__main__':
    main()
