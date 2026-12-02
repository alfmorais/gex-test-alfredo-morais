class PermanentLeadError(Exception):
    """Erro de dados ou de regra: não adianta retentar."""


class TransientLeadError(Exception):
    """Erro de infraestrutura: pode ser retentado."""
