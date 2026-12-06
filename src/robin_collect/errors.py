"""Finite operator diagnostics: never expose source text or provider exceptions."""

MESSAGES = {
    'no_enabled_queries': 'No queries are enabled. Select a batch with configure --families emails passwords --hours 1, or use run --pilot for q001 only.',
    'collection_dates_unset': 'Collection dates are unset. Use configure with an explicit query selection and --hours to create a bounded window.',
    'outside_collection_window': 'The collection window has not started or has expired. Configure a new window and use a new run ID.',
    'invalid_policy': 'The query configuration is invalid. Run doctor and inspect config/queries.json; query IDs, limits, and timezone-aware dates must be valid.',
    'invalid_query': 'Selected queries must be short, nonempty, and registered. Run queries to inspect available IDs and families.',
    'docker_cli_unavailable': 'Docker CLI was not found. Install/start Docker Desktop; on WSL enable distribution integration. Then run doctor.',
    'key_unavailable': 'The collection key is missing or has unsafe permissions. Run prepare for a new database; restore the original private key for an existing database.',
    'run_configuration_changed': 'This run used a different configuration or capture policy. Export its saved findings and start a new run ID; do not overwrite its history.',
    'run_not_found': 'No saved run has this ID. Check outputs/live or choose a new run ID with run.',
    'run_id_exists': 'This run ID already exists. Use resume for its existing work or choose a new run ID.',
    'cleanup_uncertain': 'An interrupted capture container could not be removed. Start Docker and resume this run to retry cleanup before further collection.',
    'invalid_review': 'Review fields are invalid. Use --help for supported decisions, source types, confidence, and information categories.',
    'storage_error': 'Local storage could not be read or updated. Check directory permissions, disk space, and the private key; preserve the existing database.',
    'collection_failed': 'Collection failed. Run doctor, then inspect the run manifest for safe health and attempt codes. Source content and exception text are withheld.',
}


class CollectionError(RuntimeError):
    def __init__(self, code):
        if code not in MESSAGES:
            raise ValueError('Unknown diagnostic code')
        self.code = code
        super().__init__(MESSAGES[code])


def diagnostic(code):
    if code not in MESSAGES:
        code = 'collection_failed'
    return {'status': 'blocked', 'code': code, 'next_step': MESSAGES[code]}
