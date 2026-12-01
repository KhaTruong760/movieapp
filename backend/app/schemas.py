from pydantic import BaseModel


class RegisterRequest(BaseModel):
    username: str
    email: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class MovieIdBody(BaseModel):
    id: int


class RatingUpdate(BaseModel):
    movieID: int
    rating: int
