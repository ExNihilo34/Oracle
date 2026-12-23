# Earlier history in Oracle 4.3.15

Windows 4.0.2 used a separate list for chats created in its Windows interface. Project conversations remained in the Oracle service. The current home window indexes service chat summaries and projects together with the current Windows profile, the earlier Windows profile and supported Java history.

The service is authoritative for its own chats. Opening a row fetches the conversation by identifier. Project names and chat titles are labels, never identities. Changing an earlier read-only chat requires a new local branch. Earlier sources remain unchanged.

The Java history reader targets the local Oracle-Java-v1 data directory in the main Windows profile. It rejects unsupported or unsafe records and does not open an older program. The archived program folders and model files are independent of these data sources.
