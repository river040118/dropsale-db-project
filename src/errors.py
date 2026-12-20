class AppError(Exception):
    pass


class AuthError(AppError):
    pass


class PermissionDeniedError(AppError):
    pass


class DuplicateLoginError(AppError):
    pass


class InvalidInputError(AppError):
    pass


class SoldOutOrClosedError(AppError):
    pass


class AlreadyHoldingError(AppError):
    pass


class HoldNotFoundError(AppError):
    pass


class NotOwnerError(AppError):
    pass


class AlreadyPaidError(AppError):
    pass


class HoldExpiredError(AppError):
    pass


class InsufficientPointError(AppError):
    pass


class ExpireBusyError(AppError):
    pass
