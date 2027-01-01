from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    email_sender: str
    mail_url: str = ""
