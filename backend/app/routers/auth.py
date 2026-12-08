import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from slowapi.util import get_remote_address
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.dependencies import get_current_user
from app.models import User
from app.rate_limit import AUTH_RATE_LIMIT, limiter
from app.schemas import LoginRequest, RegisterRequest
from app.services.captcha import verify_turnstile_token

router = APIRouter()


@router.get("/")
@router.post("/")
def index(request: Request, db: Session = Depends(get_db)):
    user_id = request.session.get("user_id")
    if user_id:
        user = db.get(User, user_id)
        if user:
            return {"status": "logged_in", "username": user.username}
    return {"status": "not_logged_in"}


@router.get("/register")
def register_form():
    return {"message": "Registration form"}


@router.post("/register")
@limiter.limit(AUTH_RATE_LIMIT)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    # Check the CAPTCHA first, so bots are turned away before any database work.
    client_ip = get_remote_address(request)
    captcha_passed = verify_turnstile_token(payload.captcha_token, client_ip)
    if not captcha_passed:
        raise HTTPException(
            status_code=400,
            detail="CAPTCHA verification failed. Please try again.",
        )

    if db.query(User).filter_by(username=payload.username).first():
        raise HTTPException(status_code=409, detail="Username already exists")
    if db.query(User).filter_by(email=payload.email).first():
        raise HTTPException(status_code=409, detail="Email already exists")

    hashed_pw = bcrypt.hashpw(
        payload.password.encode("utf-8"), bcrypt.gensalt()
    ).decode("utf-8")
    user = User(username=payload.username, email=payload.email, password=hashed_pw)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        # Another request registered the same username or email between our
        # check above and this insert. The UNIQUE constraints rejected it.
        db.rollback()
        raise HTTPException(status_code=409, detail="Username or email already exists")
    return JSONResponse({"message": "Registration successful"}, status_code=201)


@router.post("/login")
@limiter.limit(AUTH_RATE_LIMIT)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter_by(username=payload.username).first()
    if not user or not bcrypt.checkpw(
        payload.password.encode("utf-8"), user.password.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    request.session["user_id"] = user.id
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "email": user.email,
        }
    }


@router.get("/user")
def get_user(current: User = Depends(get_current_user)):
    return {
        "user": {
            "id": current.id,
            "username": current.username,
            "email": current.email,
        }
    }


@router.post("/logout")
def logout(request: Request, current: User = Depends(get_current_user)):
    request.session.clear()
    return {"message": "Successfully logged out"}
