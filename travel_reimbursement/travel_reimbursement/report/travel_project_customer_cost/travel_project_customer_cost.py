from travel_reimbursement.utils import report_queries as q


def execute(filters=None):
    return q.project_customer(filters or {})
