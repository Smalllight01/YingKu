"""Jellyfin API 兼容数据模型。与 Jellyfin 响应格式保持一致。"""

from __future__ import annotations
from typing import Optional, Any
from dataclasses import dataclass, field


# ─── User / Auth ────────────────────────────────────────────

@dataclass
class UserDto:
    Name: str
    ServerId: str
    Id: str = ""
    HasPassword: bool = True
    EnableAutoLogin: bool = False
    LastLoginDate: str = ""
    LastActivityDate: str = ""
    PrimaryImageTag: str = ""
    Configuration: dict | None = None
    Policy: dict | None = None


@dataclass
class SessionInfoDto:
    PlayState: dict = field(default_factory=dict)
    AdditionalUsers: list = field(default_factory=list)
    Capabilities: dict = field(default_factory=dict)
    Id: str = ""
    UserId: str = ""
    UserName: str = ""
    Client: str = ""
    LastActivityDate: str = ""
    DeviceName: str = ""
    DeviceId: str = ""
    ApplicationVersion: str = ""
    AppIconUrl: str = ""
    SupportsRemoteControl: bool = False
    SupportsTranscoding: bool = True


@dataclass
class AuthenticationResult:
    User: UserDto = field(default_factory=UserDto)
    SessionInfo: SessionInfoDto = field(default_factory=SessionInfoDto)
    AccessToken: str = ""
    ServerId: str = ""


# ─── System Info ────────────────────────────────────────────

@dataclass
class PublicSystemInfo:
    LocalAddress: str = ""
    ServerName: str = ""
    Version: str = "10.10.5"
    ProductName: str = "Jellyfin Server"
    OperatingSystem: str = "Linux"
    Id: str = ""
    StartupWizardCompleted: bool = True


# ─── Image Tags ─────────────────────────────────────────────

@dataclass
class ImageTags:
    Primary: str = ""
    Backdrop: str = ""
    Logo: str = ""
    Thumb: str = ""
    Banner: str = ""


# ─── Media Stream Info ──────────────────────────────────────

@dataclass
class MediaStream:
    Codec: str = ""
    DisplayTitle: str = ""
    IsInterlaced: bool = False
    Type: str = "Video"  # Video | Audio | Subtitle
    Index: int = 0
    IsDefault: bool = False
    IsForced: bool = False
    IsExternal: bool = False
    Width: int = 0
    Height: int = 0
    BitRate: int = 0
    BitDepth: int = 8
    Channels: int = 0
    SampleRate: int = 0
    Language: str = ""
    Profile: str = ""
    Path: str = ""
    DeliveryUrl: str = ""


# ─── Media Source Info ──────────────────────────────────────

@dataclass
class MediaSourceInfo:
    Id: str = ""
    Name: str = ""
    Path: str = ""
    Protocol: str = "File"
    Container: str = ""
    Size: int = 0
    RunTimeTicks: int = 0
    SupportsDirectPlay: bool = True
    SupportsDirectStream: bool = True
    SupportsTranscoding: bool = True
    IsRemote: bool = False
    VideoStream: MediaStream | None = None
    AudioStreams: list[MediaStream] = field(default_factory=list)
    SubtitleStreams: list[MediaStream] = field(default_factory=list)
    DefaultAudioStreamIndex: int = 0
    DefaultSubtitleStreamIndex: int | None = None
    MediaStreams: list[MediaStream] = field(default_factory=list)
    Bitrate: int = 0
    ETag: str = ""


# ─── Playback Info ──────────────────────────────────────────

@dataclass
class PlaybackInfoResponse:
    MediaSources: list[MediaSourceInfo] = field(default_factory=list)
    PlaySessionId: str = ""
    ErrorCode: str | None = None


# ─── Base Item Dto (核心) ──────────────────────────────────

@dataclass
class BaseItemDto:
    """Jellyfin 的通用媒体项模型，兼容所有类型。"""
    Name: str = ""
    Id: str = ""
    Type: str = ""          # Movie | Series | Season | Episode | CollectionFolder | ...
    MediaType: str = "Video"
    CollectionType: str = ""  # movies | tvshows (for CollectionFolder)
    Overview: str = ""
    PremiereDate: str = ""
    ProductionYear: int = 0
    CommunityRating: float = 0.0
    RunTimeTicks: int = 0
    ImageTags: dict = field(default_factory=dict)
    ImageBlurHashes: dict = field(default_factory=dict)
    UserData: dict = field(default_factory=dict)
    IndexNumber: int | None = None
    ParentIndexNumber: int | None = None
    SeasonName: str = ""
    SeriesName: str = ""
    ParentId: str = ""
    ParentLogoItemId: str = ""
    ParentLogoImageTag: str = ""
    SeriesId: str = ""
    IsFolder: bool = False
    ChildCount: int = 0
    LocationType: str = "FileSystem"


# ─── Items Query Result ─────────────────────────────────────

@dataclass
class QueryResult:
    Items: list[BaseItemDto] = field(default_factory=list)
    TotalRecordCount: int = 0
    StartIndex: int = 0
