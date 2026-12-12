from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class TechPhrase:
    pattern: str
    name: str
    version_text: str | None = None


# Longer phrases are listed first. A phrase is recorded only when it occurs in the source text.
EMPLOYMENT_TECH_PHRASES: tuple[TechPhrase, ...] = (
    TechPhrase(r"Azure Kubernetes Service \(AKS\)", "Azure Kubernetes Service (AKS)"),
    TechPhrase(r"ASP\.NET MVC/WebForms", "ASP.NET MVC/WebForms"),
    TechPhrase(r"QuickBooks Online", "QuickBooks Online"),
    TechPhrase(r"Entity Framework", "Entity Framework"),
    TechPhrase(r"Azure DevOps", "Azure DevOps"),
    TechPhrase(r"OpenID Connect", "OpenID Connect"),
    TechPhrase(r"ASP\.NET Identity", "ASP.NET Identity"),
    TechPhrase(r"ASP\.NET MVC", "ASP.NET MVC"),
    TechPhrase(r"headless CMS", "headless CMS"),
    TechPhrase(r"JD Edwards", "JD Edwards"),
    TechPhrase(r"SQL Server", "SQL Server"),
    TechPhrase(r"OAuth 2\.0", "OAuth 2.0"),
    TechPhrase(r"Node\.js", "Node.js"),
    TechPhrase(r"Next\.js", "Next.js"),
    TechPhrase(r"\.NET Core", ".NET Core"),
    TechPhrase(r"Visual Studio Code", "Visual Studio Code"),
    TechPhrase(r"GitHub Actions", "GitHub Actions"),
    TechPhrase(r"microfrontend", "microfrontend"),
    TechPhrase(r"microservices", "microservices"),
    TechPhrase(r"NServiceBus", "NServiceBus"),
    TechPhrase(r"AngularJS", "AngularJS"),
    TechPhrase(r"Angular 13", "Angular", "13"),
    TechPhrase(r"Angular 7", "Angular", "7"),
    TechPhrase(r"Sitecore 9", "Sitecore", "9"),
    TechPhrase(r"Sitecore 8", "Sitecore", "8"),
    TechPhrase(r"TypeScript", "TypeScript"),
    TechPhrase(r"Episerver", "Episerver"),
    TechPhrase(r"SignalR", "SignalR"),
    TechPhrase(r"PingOne", "PingOne"),
    TechPhrase(r"Shopify", "Shopify"),
    TechPhrase(r"Sitecore", "Sitecore"),
    TechPhrase(r"Angular", "Angular"),
    TechPhrase(r"Express", "Express"),
    TechPhrase(r"Blazor", "Blazor"),
    TechPhrase(r"Stripe", "Stripe"),
    TechPhrase(r"Python", "Python"),
    TechPhrase(r"Flask", "Flask"),
    TechPhrase(r"Nginx", "Nginx"),
    TechPhrase(r"Docker", "Docker"),
    TechPhrase(r"OpenID", "OpenID"),
    TechPhrase(r"OAuth", "OAuth"),
    TechPhrase(r"React", "React"),
    TechPhrase(r"NgRx", "NgRx"),
    TechPhrase(r"RxJS", "RxJS"),
    TechPhrase(r"CI/CD", "CI/CD"),
    TechPhrase(r"Azure", "Azure"),
    TechPhrase(r"AWS", "AWS"),
    TechPhrase(r"WCF", "WCF"),
    TechPhrase(r"Web API", "Web API"),
    TechPhrase(r"CMS", "CMS"),
    TechPhrase(r"SSO", "SSO"),
    TechPhrase(r"MFA", "MFA"),
    TechPhrase(r"PCI", "PCI"),
    TechPhrase(r"IAM", "IAM"),
    TechPhrase(r"\bGit\b", "Git"),
)


def find_technologies(text: str, phrases: tuple[TechPhrase, ...] = EMPLOYMENT_TECH_PHRASES) -> tuple[TechPhrase, ...]:
    """Return non-overlapping explicit technology mentions. Nothing is inferred from absence."""

    if not text or not phrases:
        return ()
    named = [f"(?P<p{index}>{phrase.pattern})" for index, phrase in enumerate(phrases)]
    expression = re.compile(
        rf"(?<![A-Za-z0-9+#])(?:{'|'.join(named)})(?![A-Za-z0-9+#])",
        flags=re.IGNORECASE,
    )
    found: list[TechPhrase] = []
    seen: set[tuple[str, str | None]] = set()
    for match in expression.finditer(text):
        index = next(position for position, value in enumerate(match.groups()) if value is not None)
        phrase = phrases[index]
        key = (phrase.name.casefold(), (phrase.version_text or "").casefold())
        if key in seen:
            continue
        seen.add(key)
        found.append(phrase)
    return tuple(found)


def competency_technology(bullet: str) -> TechPhrase | None:
    """Use a competency bullet as a technology only when the line itself names one product phrase."""

    match = re.match(r"^(?P<body>.+?)\s*\((?P<version>[^)]+)\)\s*$", bullet.strip())
    if match is not None:
        body = match.group("body").strip()
        mentions = find_technologies(body)
        if len(mentions) == 1 and mentions[0].version_text is None:
            return TechPhrase(mentions[0].pattern, mentions[0].name, match.group("version").strip())
        if mentions:
            return None
    mentions = find_technologies(bullet.strip())
    if len(mentions) == 1 and mentions[0].name.casefold() in bullet.casefold():
        return mentions[0]
    return None
