"""One audited expression for isolated technical verification, not approved inputs."""
from .execution import Rule
from .primitives import sum_range

CAPEX_TOTAL = Rule('F-2-F15', tuple(f'Капитальные затраты!F{i}' for i in range(7, 15)),
                   lambda *values: sum_range(values))
