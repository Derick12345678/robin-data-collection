#!/usr/bin/env python3
"""WSL-native SQLite collection controller; Windows launches transparently into WSL."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]


def main(argv=None):
    if os.name=='nt' and str(ROOT).lower().startswith('\\\\wsl.localhost\\'):
        parts=str(ROOT)[2:].split('\\')
        distro=parts[1]
        project='/'+'/'.join(parts[2:])
        return subprocess.call(['wsl.exe','-d',distro,'--cd',project,'--','python3','scripts/collect.py',*(sys.argv[1:] if argv is None else argv)])
    sys.path.insert(0,str(ROOT/'src'))
    from robin_collect.collection import prepare,load_key,collect,write_artifacts,exclusive
    from robin_collect.collection_store import CollectionStore
    from robin_collect.configuration import configure,query_catalog,config_diagnostics
    from robin_collect.errors import CollectionError,diagnostic
    from robin_collect.limits import PolicyError
    from robin_collect.taxonomy import INFORMATION_CATEGORIES,SOURCE_TYPES,CONFIDENCE_LEVELS
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','queries','configure','plan','doctor','run','resume','export','review'])
    parser.add_argument('--run-id')
    parser.add_argument('--pilot',action='store_true',help='Use only q001; does not enable the main registry')
    parser.add_argument('--families',nargs='+',help='Query families for queries/configure')
    parser.add_argument('--query-ids',nargs='+',help='Explicit query IDs to enable with configure')
    parser.add_argument('--hours',type=float,default=1,help='Collection window length for configure (default: 1)')
    parser.add_argument('--dry-run',action='store_true',help='Validate configure without changing the registry')
    parser.add_argument('--study',action='store_true',help='Configure one query per information category and up to 120 direct-page attempts')
    parser.add_argument('--check-engines',action='store_true',help='Doctor only: probe search engine availability through Tor')
    parser.add_argument('--observation-id')
    parser.add_argument('--decision',choices=['candidate','rejected','needs_review'])
    parser.add_argument('--reason')
    parser.add_argument('--reviewer')
    parser.add_argument('--categories',nargs='*',choices=INFORMATION_CATEGORIES,help='Reviewed information labels; no values explicitly records no supported labels')
    parser.add_argument('--source-type',choices=SOURCE_TYPES)
    parser.add_argument('--confidence',choices=CONFIDENCE_LEVELS,help='Confidence in classification, not breach authenticity')
    args=parser.parse_args(argv)
    if args.check_engines and args.action!='doctor':parser.error('--check-engines requires doctor')
    if args.dry_run and args.action!='configure':parser.error('--dry-run requires configure')
    if args.study and args.action!='configure':parser.error('--study requires configure')
    if (args.query_ids or args.hours!=1) and args.action!='configure':parser.error('--query-ids and --hours require configure')
    if args.families and args.action not in {'queries','configure'}:parser.error('--families requires queries or configure')
    if args.pilot and args.action not in {'plan','doctor','run'}:parser.error('--pilot requires plan, doctor, or run')
    if any(value is not None for value in [args.categories,args.source_type,args.confidence]) and args.action!='review':
        parser.error('classification fields require review')
    try:
        if args.action=='prepare':
            prepare(ROOT);result={'status':'prepared','key_printed':False}
        elif args.action=='queries':
            rows=query_catalog(ROOT)
            if args.families:
                if set(args.families)-{q['family'] for q in rows}:raise CollectionError('invalid_query')
                rows=[q for q in rows if q['family'] in args.families]
            result={'status':'ready','queries':rows,'network_activity':False}
        elif args.action=='configure':
            result=configure(ROOT,args.families or (),args.query_ids or (),args.hours,dry_run=args.dry_run,study=args.study)
        elif args.action=='plan':
            result=config_diagnostics(ROOT,args.pilot)
        elif args.action=='doctor':
            configuration=config_diagnostics(ROOT,args.pilot)
            from robin_collect.deployment import docker_binary
            try:
                docker=docker_binary()
            except RuntimeError:
                health=diagnostic('docker_cli_unavailable')
                health['exit_code']=1
            else:
                sys.path.insert(0,str(ROOT/'scripts'))
                from robin_health import diagnose
                health=diagnose(ROOT,docker,args.check_engines)
            ready=configuration['status']=='ready' and health.get('exit_code')==0
            result={'status':'ready' if ready else 'blocked','configuration':configuration,
                    'health':health,'research_search_performed':False,'model_probe_performed':False}
        elif args.action in {'run','resume'}:
            if args.action=='resume' and not args.run_id:parser.error('resume requires --run-id')
            result=collect(ROOT,args.run_id,args.pilot,args.action=='resume')
            result={key:result[key] for key in ('run_id','status','csv_file','csv_rows',
                    'rows_with_excerpts','rows_with_relevant_evidence','page_fetch_attempts','data_readiness','review_required',
                    'failed_queries','capture_warnings')}
        else:
            if not args.run_id:parser.error('export/review requires --run-id')
            from robin_collect.collection import _run_id
            _run_id(args.run_id)
            if not (ROOT/'data/live/collection.sqlite').is_file():raise CollectionError('run_not_found')
            with exclusive(ROOT/'data/live/collection.lock'):
                store=CollectionStore(ROOT/'data/live/collection.sqlite',load_key(ROOT))
                try:
                    if args.action=='review':
                        if not all([args.observation_id,args.decision,args.reason,args.reviewer]):parser.error('review requires observation, decision, reason, and opaque reviewer ID')
                        try:
                            store.review(args.observation_id,args.decision,args.reason,args.reviewer,args.run_id,
                                information_categories=args.categories,source_type=args.source_type,
                                classification_confidence=args.confidence)
                        except ValueError:
                            raise CollectionError('invalid_review') from None
                    result=write_artifacts(ROOT,store,args.run_id)
                finally:store.close()
        print(json.dumps(result,indent=2))
        return 1 if result.get('status') in {'needs_attention','blocked'} else 0
    except CollectionError as error:
        print(json.dumps(diagnostic(error.code),indent=2));return 2
    except PolicyError:
        print(json.dumps(diagnostic('invalid_policy'),indent=2));return 2
    except sqlite3.IntegrityError:
        print(json.dumps(diagnostic('run_id_exists' if args.action=='run' else 'storage_error'),indent=2));return 2
    except (OSError,sqlite3.Error):
        print(json.dumps(diagnostic('storage_error'),indent=2));return 2
    except (ValueError,RuntimeError,subprocess.SubprocessError):
        print(json.dumps(diagnostic('collection_failed'),indent=2));return 2


if __name__=='__main__':raise SystemExit(main())
