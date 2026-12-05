import re


def redact(message: str) -> str:
    message = re.sub(r"(?i)(bearer\s+)[\w.\-]+", r"\1[已隐藏]", message)
    message = re.sub(r'(?i)((?:token|password|secret|authorization|api[_-]?key)["\s]*[:=]["\s]*)[^\s,;}]+',
                     r'\1[已隐藏]', message)
    message = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "[手机号已隐藏]", message)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[邮箱已隐藏]", message)[:2000]
