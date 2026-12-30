"""Protocol-independent authorization against the exact deployed NetworkSpec."""
from typing import Annotated

from pydantic import Field

Imsi = Annotated[str, Field(pattern=r'^[0-9]{15}$')]


def authorize_ue_pair(request, dnn: str, source_imsi: str, destination_imsi: str):
    from worker.config_generator.derive import derive

    derived = derive(request.spec)
    if dnn not in {item.name for item in derived.dnns}:
        raise ValueError('DNN is not part of this deployment')
    members = {ue.imsi for ue in derived.ues if dnn in {d.name for d in ue.dnns} and not ue.refused}
    if source_imsi == destination_imsi or not {source_imsi, destination_imsi} <= members:
        raise ValueError('UE pair is not part of this DNN')
    return {dnn: [(source_imsi, destination_imsi)]}
