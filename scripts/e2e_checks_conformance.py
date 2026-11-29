"""L20.1: offline standard conformance against the shipped CoCoLo implementation."""
from e2e_core import check


@check('L20.1', group='conformance')
def l20_1_cocolo_conformance(phase):
    from cocolo_conformance import CoCoLoAdapter, FaultyAdapter, FAULTS, run
    with CoCoLoAdapter() as adapter:
        reports = run(adapter)
    phase.expect(len(reports) == 33 and all(row['passed'] for row in reports),
                 'all published STD checks pass on CoCoLo')
    for fault, std in FAULTS.items():
        with FaultyAdapter(fault) as adapter:
            reports = run(adapter, [std])
        phase.expect(len(reports) == 1 and not reports[0]['passed'],
                     'the corresponding standard check detects the seeded fault')
    phase.reason('cocolo_conformance_and_seeded_faults')
