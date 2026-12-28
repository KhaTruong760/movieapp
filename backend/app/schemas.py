from pydantic import BaseModel


class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str
    # Token from the Turnstile widget. It defaults to an empty string so a
    # missing token gets the clear "CAPTCHA failed" error instead of the
    # generic "Invalid request payload" one.
    captcha_token: str = ""


class LoginRequest(BaseModel):
    username: str
    password: str


class MovieIdBody(BaseModel):
    id: int


class RatingUpdate(BaseModel):
    movieID: int
    rating: int


class ResolveImportRowRequest(BaseModel):
    tmdb_id: int
