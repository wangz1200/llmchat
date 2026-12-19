import datetime

import fastapi as fa
import jwt

__all__ = (
    "Auth",
    "auth",
)


class Auth:

    SECRET_KEY = "llmchat"
    ALGORITHM = "HS256"
    TIMEDELTA = datetime.timedelta(hours=24)

    def __init__(
            self,
            secret_key: str = "llmchat",
            algorithm: str = "HS384",
    ):
        super().__init__()
        self.secret_key = secret_key or self.SECRET_KEY
        self.algorithm = algorithm or self.ALGORITHM

    def new(
            self,
            user_id: str | int,
            user: str,
            timedelta=None,
    ):
        timedelta = timedelta or self.TIMEDELTA
        playload = {
            "user_id": user_id,
            "user": user,
        }
        token_str = jwt.encode(
            playload,
            key=self.secret_key,
            algorithm=self.algorithm,
        )
        return token_str

    def configure(
            self,
            secret_key: str = "",
            algorithm: str = "",
    ) -> None:
        """按配置更新签名密钥与算法。"""
        self.secret_key = secret_key or self.secret_key
        self.algorithm = algorithm or self.algorithm

    def parse(
            self,
            ts: str | None = None,
    ):
        ret = (
            None if ts is None
            else jwt.decode(
                ts,
                self.secret_key,
                algorithms=[self.algorithm],
            )
        )
        return ret

    def request(
            self,
            req: fa.Request,
    ):
        try:
            ts = req.headers.get("authorization", None)
            if not ts:
                ts = req.query_params.get("token", "")
            claims = self.parse(ts.split(" ")[-1])
            # 当前令牌缺少用户 ID 时也要覆盖旧会话中的身份。
            claims["user_id"] = (
                claims.get("user_id") or claims.get("id") or claims.get("userId")
            )
            if "user" not in claims and claims.get("username"):
                claims["user"] = claims["username"]
            req.session.update(claims)
        except Exception:
            raise fa.HTTPException(
                status_code=fa.status.HTTP_401_UNAUTHORIZED,
                detail="验证用户Token失败。",
            )


auth: Auth = Auth(
    secret_key="0123456789_0123456789_0123456789",
)
