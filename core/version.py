"""Application identity — single source of the name, description and version.

Bump APP_VERSION when you publish a new build (and in file_version_info.txt).
The database remembers the highest version that has opened it and refuses
older copies (see models.check_app_version), and the updater compares it with
version.txt in the update folder.
"""

APP_NAME = "TempAccess AD"
APP_EXE = "TempAccessAD.exe"
APP_VERSION = "1.0.0"
APP_SHORT_DESCRIPTION = ("Time-limited Active Directory group access, granted and removed "
                         "on schedule, tracked by Jira ticket.")
APP_DESCRIPTION = (
    "TempAccess AD manages temporary membership in Active Directory groups. "
    "Every access request is recorded with its Jira ticket, user, group and access "
    "period. Access can be granted and removed manually or automatically at a set "
    "date and time, including on chosen weekdays. A shared database keeps a full "
    "audit trail, and several admins can work at the same time."
)
