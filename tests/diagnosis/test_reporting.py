import json

import pytest

from worker.diagnosis.reporting import save_report


def test_report_is_private_scrubbed_and_not_overwritten(tmp_path):
    path = tmp_path / 'private' / 'report.json'
    save_report(path, dict(password='secret-value', status='blocked'))
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert 'secret-value' not in path.read_text()
    with pytest.raises(FileExistsError):
        save_report(path, dict(status='other'))
    assert json.loads(path.read_text())['status'] == 'blocked'


@pytest.mark.parametrize('target_exists', [False, True])
def test_export_does_not_follow_output_symlinks(tmp_path, target_exists):
    target = tmp_path / 'target.json'
    if target_exists:
        target.write_text('existing evidence')
    output = tmp_path / 'output.json'
    output.symlink_to(target)
    with pytest.raises(FileExistsError):
        save_report(output, dict(health='unknown'))
    assert output.is_symlink()
    if target_exists:
        assert target.read_text() == 'existing evidence'
    else:
        assert not target.exists()
