"""API 的輸入／輸出格式（Pydantic）。

JSON 欄位一律使用 camelCase（例如 payerId、participantIds），Python 內部使用 snake_case。
"""

from datetime import datetime
from enum import Enum
from typing import Annotated, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StringConstraints, model_validator
from pydantic.alias_generators import to_camel


MAX_MEMBERS = 30  # BR-08
MAX_AMOUNT = 10_000_000
MAX_PASSWORD_BYTES = 72  # bcrypt 的硬性上限

# BR-01：金額為新台幣整數「元」，必須大於 0（StrictInt 會拒絕 4200.5、"4200" 這類輸入）
Amount = Annotated[StrictInt, Field(gt=0, le=MAX_AMOUNT, examples=[4200])]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# ---------- 群組與成員 ----------


class GroupCreate(CamelModel):
    name: Name = Field(examples=["墾丁出遊"])
    members: List[Name] = Field(
        default_factory=list,
        max_length=MAX_MEMBERS,
        description="（可選）建立時一起加入的成員名稱",
        examples=[["小明", "小華", "小美", "阿傑", "阿哲", "小芳"]],
    )


class MemberCreate(CamelModel):
    name: Name = Field(examples=["小明"])


class MemberOut(CamelModel):
    id: str
    name: str


class GroupOut(CamelModel):
    id: str
    name: str
    currency: str
    members: List[MemberOut]
    created_at: datetime


# ---------- 支出 ----------


class SplitType(str, Enum):
    equal = "equal"
    custom = "custom"


class ShareIn(CamelModel):
    member_id: str
    amount: Amount


class ExpenseIn(CamelModel):
    """平分（equal）時填 participantIds；自訂金額（custom）時填 shares。"""

    description: Description = Field(examples=["海鮮晚餐"])
    payer_id: str = Field(examples=["m3"])
    amount: Amount
    split_type: SplitType = SplitType.equal
    participant_ids: Optional[List[str]] = Field(
        default=None, examples=[["m1", "m2", "m3", "m4", "m5", "m6"]]
    )
    shares: Optional[List[ShareIn]] = None

    @model_validator(mode="after")
    def check_split_fields(self):
        if self.split_type == SplitType.equal:
            if not self.participant_ids:
                raise ValueError("平分（equal）時必須提供 participantIds，且至少 1 人")
            if self.shares is not None:
                raise ValueError("平分（equal）時不要提供 shares")
        else:
            if not self.shares:
                raise ValueError("自訂金額（custom）時必須提供 shares，且至少 1 人")
            if self.participant_ids is not None:
                raise ValueError("自訂金額（custom）時不要提供 participantIds")
        return self


class ShareOut(CamelModel):
    member_id: str
    amount: int


class ExpenseOut(CamelModel):
    id: str
    description: str
    payer_id: str
    amount: int
    split_type: SplitType
    shares: List[ShareOut]
    created_at: datetime


# ---------- 還款 ----------


class PaymentIn(CamelModel):
    from_member_id: str = Field(examples=["m2"])
    to_member_id: str = Field(examples=["m4"])
    amount: Amount = Field(examples=[2400])
    note: Optional[Annotated[str, StringConstraints(max_length=100)]] = None


class PaymentOut(CamelModel):
    id: str
    from_member_id: str
    to_member_id: str
    amount: int
    note: Optional[str] = None
    created_at: datetime


# ---------- 淨額與結算 ----------


class BalanceOut(CamelModel):
    member_id: str
    name: str
    paid: int = Field(description="自己付的支出總額")
    share: int = Field(description="自己應分攤的總額")
    sent: int = Field(description="已付出的還款")
    received: int = Field(description="已收到的還款")
    net: int = Field(description="淨額 = paid - share + sent - received；正數該收錢、負數該付錢")


class BalancesOut(CamelModel):
    group_id: str
    balances: List[BalanceOut]


class TransferOut(CamelModel):
    from_: str = Field(alias="from")
    to: str
    amount: int
    from_name: Optional[str] = None
    to_name: Optional[str] = None


class SettlementOut(CamelModel):
    group_id: Optional[str] = None
    algorithm: str = Field(description="exact = 保證最少；greedy = 人數多時的快速解")
    transfer_count: int
    transfers: List[TransferOut]


class CalculateIn(CamelModel):
    """不需要建立群組，直接輸入每個人的淨額來計算結算（FR-09）。"""

    balances: Dict[Name, StrictInt] = Field(
        examples=[{"小明": -1920, "小華": -2400, "小美": 1920, "阿傑": 4800, "阿哲": -1800, "小芳": -600}]
    )

    @model_validator(mode="after")
    def check_balances(self):
        if len(self.balances) > 100:
            raise ValueError("一次最多計算 100 人")
        total = sum(self.balances.values())
        if total != 0:
            raise ValueError(f"淨額總和必須為 0，目前為 {total}")
        return self


# ---------- 登入驗證 ----------


Username = Annotated[
    str,
    # to_lower：帳號不分大小寫，一律存成小寫（GgyyUser 與 ggyyuser 是同一個帳號）
    StringConstraints(
        strip_whitespace=True, to_lower=True, min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$"
    ),
    Field(description="3~50 字，僅限英數字與 _ . -，不分大小寫", examples=["ggyy_demo"]),
]


class RegisterIn(CamelModel):
    username: Username
    password: str = Field(min_length=8, max_length=72, examples=["Passw0rd!"])

    @model_validator(mode="after")
    def check_password_bytes(self):
        # bcrypt 只處理前 72 個 byte；中文一字 3 bytes，字數檢查不夠，要看實際 byte 數
        size = len(self.password.encode("utf-8"))
        if size > MAX_PASSWORD_BYTES:
            raise ValueError(f"密碼過長（{size} bytes），上限為 {MAX_PASSWORD_BYTES} bytes")
        return self


class LoginIn(CamelModel):
    username: Username
    password: str = Field(min_length=1, max_length=200, examples=["Passw0rd!"])


class UserOut(CamelModel):
    id: int
    username: str
    created_at: datetime


class TokenOut(CamelModel):
    access_token: str = Field(description="放進 Authorization: Bearer <token>")
    token_type: str = Field(default="bearer", examples=["bearer"])
    expires_in: int = Field(description="有效秒數", examples=[3600])
