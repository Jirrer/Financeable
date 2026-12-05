class InvalidUser(Exception): pass
class BadUploadType(Exception): pass
class BadTransactionType(Exception): pass
class BadDateInput(Exception): pass
class NullDateInput(Exception): pass
class MissingHeader(Exception):
    def __init__(self, headers:list , message="Missing Required Header"):
            self.headers = headers
            super().__init__(f"{message}: {', '.join(headers)}")

class NullReturnType(Exception): pass
class BadReturnType(Exception): pass
class BadUploadData(Exception): pass
class BadDatabasePath(Exception): pass
class UnknownPurchaseCategory(Exception):
    def __init__(self, category, message="Unknown Purchase Category"):
        self.category = category
        super().__init__(f"{message}: {category}")
