from travel_reimbursement.utils import report_queries as q


def execute(filters=None):
    return q.pending_approvals(filters or {})
