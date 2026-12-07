"""Dati in ingresso delle API (validati da pydantic)."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..tiles import MIN_MB, MAX_MB


class LoginIn(BaseModel):
    username: str
    password: str


class SetupIn(BaseModel):
    username: str = Field(..., pattern=r"^[A-Za-z0-9_.-]{2,32}$")
    password: str = Field(..., min_length=8, max_length=128)


class CliIn(BaseModel):
    node: str
    cmd: str
    confirm: bool = False


class TrackerIn(BaseModel):
    contact: str | None = Field(None, max_length=64)
    label: str | None = Field(None, max_length=40)
    interval_min: int | None = Field(None, ge=5, le=720)
    active_hours: str | None = None
    offline_alert_min: int | None = Field(None, ge=10, le=1440)
    low_battery_v: float | None = Field(None, ge=0, le=5)
    paused: bool | None = None
    moving_interval_min: int | None = Field(None, ge=0, le=720)


class NodeAlertsIn(BaseModel):
    new: bool | None = None
    gone: str | None = Field(None, pattern=r"^(off|repeaters|all)$")
    gone_h: int | None = Field(None, ge=1, le=24 * 30)


class PublishIn(BaseModel):
    enabled: bool | None = None
    url: str | None = Field(None, max_length=300, pattern=r"^(|https://[^\s]+)$")
    token: str | None = Field(None, max_length=200)
    clear_token: bool | None = None
    interval_min: int | None = Field(None, ge=5, le=1440)
    grid_m: int | None = Field(None, ge=0, le=5000)
    companions: bool | None = None
    title: str | None = Field(None, max_length=80)
    sections: list[str] | None = None


class SensorRuleIn(BaseModel):
    type: str = Field(..., min_length=1, max_length=40)
    channel: int = Field(..., ge=0, le=255)
    op: str = Field(..., pattern=r"^[<>]$")
    value: float


class RepeaterIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    password: str = Field("", max_length=64)


class FirmwareIn(BaseModel):
    board: str | None = Field(None, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    confirm: bool = False


class FirmwareScheduleIn(BaseModel):
    kind: str = Field(..., pattern=r"^(gateway|repeaters)$")
    enabled: bool
    day: int = Field(6, ge=0, le=7)
    time: str = Field("09:00", pattern=r"^\d{1,2}[:.]\d{2}$")


class GatewayIn(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=31)
    lat: float | None = Field(None, ge=-90, le=90)
    lon: float | None = Field(None, ge=-180, le=180)
    share_location: bool | None = None
    tx_power: int | None = Field(None, ge=1, le=30)
    radio_freq: float | None = Field(None, ge=137, le=1020)
    radio_bw: float | None = None
    radio_sf: int | None = Field(None, ge=5, le=12)
    radio_cr: int | None = Field(None, ge=5, le=8)
    confirm_radio: bool = False


class MaintenanceIn(BaseModel):
    retention_days: int | None = Field(None, ge=0, le=3650)
    backup_telegram: bool | None = None
    backup_password: str | None = Field(None, max_length=128)   # "" = togli la password
    backup_kind: str | None = Field(None, pattern="^(completo|configurazione|dati)$")   # inviato su Telegram


class RestoreIn(BaseModel):
    token: str = Field(..., max_length=64)
    data: bool = False
    config: bool = False
    settings: bool = False   # impostazioni della pagina (impostazioni.json del backup della configurazione)


class ReportIn(BaseModel):
    enabled: bool
    time: str = Field("21:00", pattern=r"^\d{1,2}[:.]\d{2}$")
    # riepilogo settimanale della rete: acceso, giorno (0 = lunedì) e ora
    weekly: bool | None = None
    weekly_day: int | None = Field(None, ge=0, le=6)
    weekly_time: str | None = Field(None, pattern=r"^\d{1,2}[:.]\d{2}$")


class BatteryAlertsIn(BaseModel):
    batt_repeat_h: int | None = Field(None, ge=0, le=168)
    batt_quiet: str | None = None


class TileCacheIn(BaseModel):
    enabled: bool | None = None
    max_mb: int | None = Field(None, ge=MIN_MB, le=MAX_MB)


class ChatIn(BaseModel):
    kind: str = Field(..., pattern=r"^(dm|chan)$")
    peer: str = Field(..., min_length=1, max_length=64)
    text: str = Field(..., min_length=1, max_length=400)


class ChatReadIn(BaseModel):
    kind: str = Field(..., pattern=r"^(dm|chan)$")
    peer: str = Field(..., min_length=1, max_length=64)


class FavoriteIn(BaseModel):
    on: bool


class ContactSettingsIn(BaseModel):
    manual_add: bool


class AutoAddIn(BaseModel):
    types: list[Literal["companion", "ripetitore", "room server", "sensore"]] = []
    overwrite: bool = False
    max_hops: Optional[int] = Field(None, ge=0, le=64)   # None = lascia com'è


class CleanupIn(BaseModel):
    enabled: bool | None = None
    days: int | None = Field(None, ge=7, le=365)
    relays: bool | None = None


class SolarIn(BaseModel):
    enabled: bool | None = None
    alerts: bool | None = None


class AlertChartsIn(BaseModel):
    enabled: bool


class UserIn(BaseModel):
    username: str | None = Field(None, pattern=r"^[A-Za-z0-9_.-]{2,32}$")
    password: str | None = Field(None, min_length=6, max_length=128)
    role: str | None = Field(None, pattern=r"^(admin|viewer)$")
