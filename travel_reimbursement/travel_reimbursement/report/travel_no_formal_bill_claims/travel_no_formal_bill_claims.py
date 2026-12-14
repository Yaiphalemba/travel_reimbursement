from travel_reimbursement.utils import report_queries as q


def execute(filters=None):
    return q.no_formal_bill(filters or {})
