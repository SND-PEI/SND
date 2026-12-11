"""Shared storage/runtime redaction must keep measurements while removing credentials."""
from copy import deepcopy
from shared.diagnosis_safety import bounded, scrub
from worker.diagnosis.evidence import _scrub


def test_nested_api_keys_and_tokens_are_scrubbed_without_changing_metrics():
    value={'API_KEY':'key-value','nested':[{'apiKey':'other-value','authorization':'Bearer private'}],
           'measurements':[{'name':'received_bitrate','value':900000.0,'unit':'bps'}]}
    original=deepcopy(value)
    clean=scrub(value)
    assert clean['API_KEY']==clean['nested'][0]['apiKey']=='[REDACTED]'
    assert 'private' not in str(clean) and 'other-value' not in str(clean)
    assert clean['measurements']==value['measurements'] and value==original
    assert _scrub(value)['measurements'] == clean['measurements']
    assert _scrub({'password': 'secret-value'}) == {'password': '[REDACTED]'}


def test_quoted_credentials_and_private_key_blocks_are_scrubbed():
    value='password="two words" api_key=credential Bearer bearer-value\n-----BEGIN PRIVATE KEY-----\nkey-data\n-----END PRIVATE KEY-----'
    clean=scrub(value)
    assert all(secret not in clean for secret in ('two words','credential','bearer-value','key-data'))


def test_redaction_expansion_cannot_bypass_output_limit():
    value={'api_key':'x','lines':['token=x']*1500}
    assert bounded(value)=={'error':'output_limit_exceeded'}
