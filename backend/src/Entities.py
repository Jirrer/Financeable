from enum import Enum, auto

class ClassifierType(Enum):
    Transaction = auto()
    Income = auto()
    Purchase = auto()

class TransactionType(Enum):
    INCOME = auto()
    PURCHASE = auto()
    TRANSFER = auto()
    UNDEFINED = auto()

class PurchaseType(Enum):
    MISC = auto()
    FOOD_DRINK = auto()
    GAS = auto()
    SUBSCRIPTION = auto()
    SHOPPING = auto()
    RENT = auto()
    LOAN = auto()

class IncomeType(Enum):
    PAYROLL = auto()
    PASSIVE = auto()

class TransferType(Enum):
    TRANSFER = auto()