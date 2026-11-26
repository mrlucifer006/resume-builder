"""
keywords.py — Tech skill dictionary, keyword extraction, and ATS boundary matching.
"""

import re
from typing import Dict, List, Set

STOPWORDS = {
    # Standard English stopwords
    "a", "about", "above", "after", "again", "against", "all", "am", "an", "and",
    "any", "are", "aren't", "as", "at", "be", "because", "been", "before", "being",
    "below", "between", "both", "but", "by", "can't", "cannot", "could", "couldn't",
    "did", "didn't", "do", "does", "doesn't", "doing", "don't", "down", "during",
    "each", "few", "for", "from", "further", "had", "hadn't", "has", "hasn't",
    "have", "haven't", "having", "he", "he'd", "he'll", "he's", "her", "here",
    "here's", "hers", "herself", "him", "himself", "his", "how", "how's", "i",
    "i'd", "i'll", "i'm", "i've", "if", "in", "into", "is", "isn't", "it", "it's",
    "its", "itself", "let's", "me", "more", "most", "mustn't", "my", "myself",
    "no", "nor", "not", "of", "off", "on", "once", "only", "or", "other", "ought",
    "our", "ours", "ourselves", "out", "over", "own", "same", "shan't", "she",
    "she'd", "she'll", "she's", "should", "shouldn't", "so", "some", "such",
    "than", "that", "that's", "the", "their", "theirs", "them", "themselves",
    "then", "there", "there's", "these", "they", "they'd", "they'll", "they're",
    "they've", "this", "those", "through", "to", "too", "under", "until", "up",
    "very", "was", "wasn't", "we", "we'd", "we'll", "we're", "we've", "were",
    "weren't", "what", "what's", "when", "when's", "where", "where's", "which",
    "while", "who", "who's", "whom", "why", "why's", "with", "won't", "would",
    "wouldn't", "you", "you'd", "you'll", "you're", "you've", "your", "yours",
    "yourself", "yourselves",
    # Job-posting boilerplate & resume common words
    "experience", "candidate", "responsibilities", "ability", "strong", "team",
    "work", "years", "role", "company", "including", "etc", "plus", "preferred",
    "required", "skills", "knowledge", "good", "excellent", "working", "degree",
    "qualifications", "opportunity", "equal", "employment", "benefits", "position",
    "job", "description", "requirements", "environment", "successful", "looking",
    "ideal", "join", "help", "build", "collaborate", "fast-paced", "hands-on",
    "proven", "demonstrated", "track", "record", "minimum", "maximum", "status",
    "gender", "race", "religion", "sexual", "orientation", "disability", "veteran",
    "regard", "without", "applicant", "consideration", "receive", "qualified",
    "growth", "impact", "mission", "drive", "deliver", "solutions", "high-quality",
    "complex", "problems", "solving", "communication", "interpersonal", "written",
    "verbal", "proficiency", "proficient", "familiarity", "understanding", "solid",
    "passion", "passionate", "motivated", "self-starter", "dynamic", "culture",
    "competitive", "salary", "full-time", "part-time", "contract", "intern", "internship",
    "bachelor", "master", "phd", "computer", "science", "engineering", "equivalent",
}

# Canonical tech skill -> list of aliases / synonyms
SKILL_ALIASES: Dict[str, List[str]] = {
    # Core Languages
    "Python": ["python", "python3", "py"],
    "JavaScript": ["javascript", "js", "es6", "ecmascript"],
    "TypeScript": ["typescript", "ts"],
    "Java": ["java", "jdk", "jvm"],
    "C++": ["c++", "cpp"],
    "C": ["c"],  # handled with special token logic
    "C#": ["c#", "csharp", "c sharp"],
    "Go": ["golang", "go"],  # handled with special token logic
    "Rust": ["rust", "rustlang"],
    "Ruby": ["ruby"],
    "PHP": ["php"],
    "Swift": ["swift"],
    "Kotlin": ["kotlin"],
    "R": ["r"],  # handled with special token logic
    "Dart": ["dart"],
    "Scala": ["scala"],
    "Shell": ["shell", "sh"],
    "Bash": ["bash"],
    "HTML": ["html", "html5"],
    "CSS": ["css", "css3"],
    "SQL": ["sql"],
    "NoSQL": ["nosql"],
    "Assembly": ["assembly", "asm"],
    "MATLAB": ["matlab", "mathworks"],

    # Frontend Frameworks & Libraries
    "React": ["react", "react.js", "reactjs"],
    "Next.js": ["next.js", "nextjs", "next"],
    "Vue.js": ["vue", "vue.js", "vuejs"],
    "Angular": ["angular", "angularjs"],
    "Svelte": ["svelte", "sveltekit"],
    "Tailwind CSS": ["tailwind", "tailwindcss", "tailwind css"],
    "Bootstrap": ["bootstrap"],
    "jQuery": ["jquery"],
    "Redux": ["redux", "redux toolkit"],

    # Backend Frameworks & Runtimes
    "Node.js": ["node.js", "nodejs", "node"],
    "Express": ["express", "express.js", "expressjs"],
    "Django": ["django"],
    "Flask": ["flask"],
    "FastAPI": ["fastapi", "fast-api"],
    "Spring Boot": ["spring boot", "springboot", "spring framework", "spring"],
    "ASP.NET": ["asp.net", "dotnet", ".net", ".net core"],
    "Ruby on Rails": ["ruby on rails", "rails"],
    "Laravel": ["laravel"],
    "NestJS": ["nestjs", "nest.js"],

    # Mobile & Cross-Platform
    "Flutter": ["flutter"],
    "React Native": ["react native", "react-native"],
    "Android": ["android", "android sdk"],
    "iOS": ["ios", "ios sdk"],

    # Cloud & DevOps
    "AWS": ["aws", "amazon web services", "ec2", "s3", "lambda"],
    "Azure": ["azure", "microsoft azure"],
    "GCP": ["gcp", "google cloud", "google cloud platform"],
    "Docker": ["docker", "containerization", "containers"],
    "Kubernetes": ["kubernetes", "k8s"],
    "Terraform": ["terraform"],
    "Ansible": ["ansible"],
    "Jenkins": ["jenkins"],
    "GitHub Actions": ["github actions", "gh actions"],
    "GitLab CI": ["gitlab ci", "gitlab ci/cd"],
    "CI/CD": ["ci/cd", "ci cd", "continuous integration", "continuous delivery", "continuous deployment"],
    "Linux": ["linux", "ubuntu", "debian", "centos", "redhat", "fedora"],
    "Unix": ["unix"],
    "Nginx": ["nginx"],
    "Apache": ["apache", "apache http server"],
    "Helm": ["helm"],
    "Prometheus": ["prometheus"],
    "Grafana": ["grafana"],

    # Databases & Caches
    "PostgreSQL": ["postgresql", "postgres", "psql"],
    "MySQL": ["mysql"],
    "SQLite": ["sqlite", "sqlite3"],
    "MongoDB": ["mongodb", "mongo"],
    "Redis": ["redis"],
    "Elasticsearch": ["elasticsearch", "elastic search", "elk stack", "elk"],
    "Cassandra": ["cassandra", "apache cassandra"],
    "DynamoDB": ["dynamodb"],
    "Oracle": ["oracle db", "oracle database"],
    "Firebase": ["firebase", "firestore"],
    "Supabase": ["supabase"],
    "Snowflake": ["snowflake"],
    "MariaDB": ["mariadb"],
    "Neo4j": ["neo4j", "graph database"],

    # AI, ML & Data Science
    "Machine Learning": ["machine learning", "ml"],
    "Deep Learning": ["deep learning", "dl", "neural networks", "neural network"],
    "Computer Vision": ["computer vision", "cv", "image processing"],
    "Natural Language Processing": ["natural language processing", "nlp"],
    "LLM": ["llm", "llms", "large language models", "large language model"],
    "Generative AI": ["generative ai", "genai", "gen ai"],
    "PyTorch": ["pytorch", "torch"],
    "TensorFlow": ["tensorflow", "tf"],
    "Keras": ["keras"],
    "scikit-learn": ["scikit-learn", "sklearn"],
    "OpenCV": ["opencv", "cv2"],
    "Pandas": ["pandas"],
    "NumPy": ["numpy"],
    "SciPy": ["scipy"],
    "YOLO": ["yolo", "yolov8", "yolov5"],
    "YAMNet": ["yamnet"],
    "Hugging Face": ["hugging face", "huggingface", "transformers"],
    "LangChain": ["langchain"],
    "LlamaIndex": ["llamaindex", "llama index"],
    "Ollama": ["ollama"],
    "Data Science": ["data science"],
    "Big Data": ["big data"],
    "Apache Spark": ["spark", "apache spark", "pyspark"],
    "Apache Kafka": ["kafka", "apache kafka"],
    "Hadoop": ["hadoop"],
    "D3.js": ["d3.js", "d3", "d3js"],

    # Embedded, IoT & Hardware
    "ESP32": ["esp32", "esp8266", "esp-idf"],
    "Arduino": ["arduino"],
    "Raspberry Pi": ["raspberry pi", "raspi"],
    "MicroPython": ["micropython"],
    "IoT": ["iot", "internet of things", "iiot"],
    "Embedded Systems": ["embedded systems", "embedded c", "embedded"],
    "FreeRTOS": ["freertos", "rtos"],
    "Bluetooth": ["bluetooth", "ble"],
    "MQTT": ["mqtt"],

    # Architecture, APIs & Concepts
    "REST API": ["rest api", "restful", "rest apis", "rest", "restful api"],
    "Backend Development": ["backend development", "back-end development"],
    "Mobile Development": ["mobile development", "mobile app development"],
    "GraphQL": ["graphql"],
    "gRPC": ["grpc"],
    "Microservices": ["microservices", "microservice architecture", "microservice"],
    "System Design": ["system design", "distributed systems", "distributed system"],
    "Data Structures": ["data structures", "dsa"],
    "Algorithms": ["algorithms", "algorithm"],
    "Object-Oriented Programming": ["object-oriented programming", "oop"],
    "Agile": ["agile", "scrum", "kanban"],
    "Git": ["git", "github", "gitlab", "version control"],
    "Unit Testing": ["unit testing", "unit tests", "pytest", "junit"],
    "Integration Testing": ["integration testing", "integration tests"],
    "Test Automation": ["test automation", "automated testing", "selenium", "playwright"],
    "Design Patterns": ["design patterns", "design pattern"],
    "Cybersecurity": ["cybersecurity", "security", "cryptography", "encryption"],
    "Computer Networks": ["computer networks", "networking", "tcp/ip", "dns", "http", "https"],
}

# Canonical skill implications: having key implies having values.
# Keep conservative — only mark truly implied skills.
IMPLIES: Dict[str, List[str]] = {
    "MySQL": ["SQL"],
    "SQLite": ["SQL"],
    "PostgreSQL": ["SQL"],
    "MariaDB": ["SQL"],
    "Oracle": ["SQL"],
    "GitHub Actions": ["CI/CD", "Git"],
    "GitLab CI": ["CI/CD", "Git"],
    "Jenkins": ["CI/CD"],
    "Docker": ["Containerization"],
    "Flask": ["REST API", "Python", "Backend Development"],
    "Django": ["REST API", "Python", "Backend Development"],
    "FastAPI": ["REST API", "Python", "Backend Development"],
    "TensorFlow": ["Deep Learning", "Machine Learning"],
    "PyTorch": ["Deep Learning", "Machine Learning"],
    "Keras": ["Deep Learning", "Machine Learning"],
    "YOLO": ["Deep Learning", "Machine Learning", "Computer Vision"],
    "Deep Learning": ["Machine Learning"],
    "OpenCV": ["Computer Vision"],
    "Firebase": ["NoSQL"],
    "MongoDB": ["NoSQL"],
    "ESP32": ["Embedded Systems", "IoT"],
    "Arduino": ["Embedded Systems", "IoT"],
    "Flutter": ["Mobile Development"],
    "Java": ["Object-Oriented Programming"],
    "C++": ["Object-Oriented Programming"],
    "Python": ["Object-Oriented Programming"],
}

GENERIC_ROLE_WORDS: Set[str] = {
    "intern", "interns", "internship", "internships",
    "developer", "developers", "engineer", "engineers", "engineering",
    "role", "roles", "position", "positions",
    "team", "teams", "company", "companies",
    "candidate", "candidates", "opportunity", "opportunities",
    "location", "locations", "overview", "about",
    "title", "remote", "hybrid", "onsite",
}

VERBS: Set[str] = {
    "assist", "assists", "assisted", "assisting",
    "build", "builds", "building", "built",
    "write", "writes", "writing", "written",
    "communicate", "communicates", "communicated", "communicating",
    "optimize", "optimizes", "optimized", "optimizing",
    "use", "uses", "used", "using",
    "develop", "develops", "developed", "developing",
    "design", "designs", "designed", "designing",
    "implement", "implements", "implemented", "implementing",
    "maintain", "maintains", "maintained", "maintaining",
    "deploy", "deploys", "deployed", "deploying",
    "integrate", "integrates", "integrated", "integrating",
    "handle", "handles", "handled", "handling",
    "work", "works", "worked", "working",
    "join", "joins", "joined", "joining",
    "package", "packages", "packaged", "packaging",
    "collaborate", "collaborates", "collaborated", "collaborating",
    "support", "supports", "supported", "supporting",
    "interface", "interfaces", "interfaced", "interfacing",
    "containerize", "containerizes", "containerized", "containerizing",
    "create", "creates", "created", "creating",
    "manage", "manages", "managed", "managing",
    "analyze", "analyzes", "analyzed", "analyzing",
    "test", "tests", "tested", "testing",
    "debug", "debugs", "debugged", "debugging",
    "lead", "leads", "led", "leading",
    "help", "helps", "helped", "helping",
    "need", "needs", "needed", "needing",
    "require", "requires", "required", "requiring",
    "prefer", "prefers", "preferred", "preferring",
    "include", "includes", "included", "including",
    "provide", "provides", "provided", "providing",
    "enable", "enables", "enabled", "enabling",
    "improve", "improves", "improved", "improving",
    "drive", "drives", "driven", "driving",
    "deliver", "delivers", "delivered", "delivering",
    "understand", "understands", "understood", "understanding",
    "know", "knows", "knew", "known", "knowing",
    "perform", "performs", "performed", "performing",
    "run", "runs", "ran", "running",
    "read", "reads", "reading",
    "scale", "scales", "scaled", "scaling",
    "stream", "streams", "streamed", "streaming",
    "process", "processes", "processed", "processing",
    "ensure", "ensures", "ensured", "ensuring",
    "look", "looks", "looked", "looking",
    "seek", "seeks", "sought", "seeking",
    "will", "would", "should", "must", "can", "may",
}

NON_NOUN_JD_WORDS: Set[str] = {
    "high", "low", "real", "time", "scalable", "robust", "clean", "cross",
    "functional", "effectively", "specifically", "predictive", "desirable",
    "continuous", "relational", "eager", "basic", "core", "familiar",
    "enterprise", "modern", "various", "multiple", "several", "key",
}

DOMAIN_TERMS: Set[str] = {
    "api design",
    "system design",
    "data pipelines",
    "data pipeline",
    "unit testing",
    "code review",
    "version control",
    "relational databases",
    "relational database",
    "problem solving",
    "object oriented",
    "web development",
    "software development",
    "backend development",
    "frontend development",
    "mobile development",
    "cloud computing",
    "data structures",
    "data analysis",
    "query optimization",
}

# Compile custom boundaries: (?<![A-Za-z0-9+#.]) ... (?![A-Za-z0-9+#])
# Allows characters like C++ and C# without word character collisions.
BOUNDARY_LEFT = r"(?<![A-Za-z0-9+#.])"
BOUNDARY_RIGHT = r"(?![A-Za-z0-9+#])"


def _build_skill_pattern(canonical: str, alias: str) -> re.Pattern:
    """Build a regex pattern for a single alias of a skill."""
    escaped = re.escape(alias)
    # Special casing for short single-letter or ambiguous language names
    if canonical == "Go":
        if alias.lower() == "golang":
            return re.compile(rf"{BOUNDARY_LEFT}golang{BOUNDARY_RIGHT}", re.IGNORECASE)
        # Match standalone capital 'Go' only
        return re.compile(rf"{BOUNDARY_LEFT}Go{BOUNDARY_RIGHT}")
    if canonical == "R":
        # Match standalone capital 'R' only
        return re.compile(rf"{BOUNDARY_LEFT}R{BOUNDARY_RIGHT}")
    if canonical == "C":
        # Standalone capital 'C' with strict boundaries so C++ or C# don't trigger it
        return re.compile(rf"{BOUNDARY_LEFT}C{BOUNDARY_RIGHT}")

    # General alias: case-insensitive
    return re.compile(rf"{BOUNDARY_LEFT}{escaped}{BOUNDARY_RIGHT}", re.IGNORECASE)


# Precompile regex patterns for each canonical skill
_COMPILED_SKILLS: Dict[str, List[re.Pattern]] = {}
for _canon, _aliases in SKILL_ALIASES.items():
    _patterns = []
    for _a in _aliases:
        _patterns.append(_build_skill_pattern(_canon, _a))
    _COMPILED_SKILLS[_canon] = _patterns


def find_skills(text: str) -> Set[str]:
    """Find all canonical skills present in text."""
    if not text:
        return set()
    found = set()
    for canon, patterns in _COMPILED_SKILLS.items():
        for pat in patterns:
            if pat.search(text):
                found.add(canon)
                break
    return found


def contains(text: str, keyword: str) -> bool:
    """
    Check if keyword is in text.
    Uses canonical skill alias/boundary rules if keyword matches a known canonical skill,
    otherwise performs a case-insensitive boundary match.
    """
    if not text or not keyword:
        return False
    if keyword in _COMPILED_SKILLS:
        for pat in _COMPILED_SKILLS[keyword]:
            if pat.search(text):
                return True
        return False

    # Check if keyword is an alias of any canonical skill
    for canon, aliases in SKILL_ALIASES.items():
        if keyword.lower() in [a.lower() for a in aliases]:
            for pat in _COMPILED_SKILLS[canon]:
                if pat.search(text):
                    return True
            return False

    escaped = re.escape(keyword.strip())
    pat = re.compile(rf"{BOUNDARY_LEFT}{escaped}{BOUNDARY_RIGHT}", re.IGNORECASE)
    return bool(pat.search(text))


_LINUX_SUPPORT_RE = re.compile(
    r"(?<![A-Za-z0-9+#.])(?:linux|ubuntu|debian|centos|redhat|fedora|alsa|v4l2|systemd)(?![A-Za-z0-9+#])",
    re.IGNORECASE,
)


def expand_skills(skills: Set[str]) -> Set[str]:
    """Expand a set of canonical skills with implied skills from IMPLIES."""
    expanded = set(skills)
    changed = True
    while changed:
        changed = False
        for s in list(expanded):
            for implied in IMPLIES.get(s, []):
                if implied not in expanded:
                    expanded.add(implied)
                    changed = True
    return expanded


def candidate_skills(text: str) -> Set[str]:
    """
    Find all canonical skills a candidate possesses (direct + implied).
    Linux is treated as supported ONLY if text mentions Linux/Ubuntu/ALSA/V4L2/systemd.
    """
    if not text:
        return set()
    direct = find_skills(text)
    if _LINUX_SUPPORT_RE.search(text):
        direct.add("Linux")
    return expand_skills(direct)


def _is_verb_ish(word: str) -> bool:
    """Return True if word is in VERBS or has a verb-like -ing/-ed inflection."""
    return word in VERBS or word.endswith("ing") or word.endswith("ed")


def _extract_phrases(jd_text: str) -> List[str]:
    """
    Split JD text into sentence/phrase chunks on . , ; : ( ) / newlines and bullet chars.
    Never allow bigrams to span across these splits.
    """
    # Normalize line-leading or spaced bullet hyphens/asterisks into newlines
    normalized = re.sub(r"(?m)^\s*[-*]\s+", "\n", jd_text)
    normalized = re.sub(r"\s+[-*]\s+", "\n", normalized)
    return [p.strip() for p in re.split(r"[.,;:()/\r\n•●○◦▪▫‣⁃—–*]+", normalized) if p.strip()]


def extract_keywords(
    jd_text: str,
    company: str = "",
    role: str = "",
    top_n: int = 12,
) -> Dict[str, List[str]]:
    """
    Extract skills and top weighted non-stopword unigrams/bigrams from JD text.
    Returns:
        {
            "skills": sorted list of canonical skills found,
            "terms": top weighted nouns/domain bigrams (capped at min(top_n, 12)),
            "all": skills + terms deduped
        }
    """
    if not jd_text:
        return {"skills": [], "terms": [], "all": []}

    skills_set = find_skills(jd_text)
    sorted_skills = sorted(skills_set)

    # Tokens from company name to strip from terms
    company_tokens: Set[str] = set()
    if company:
        for tok in re.findall(r"[a-z0-9+#]+", company.lower()):
            if len(tok) >= 2 and tok not in {"of", "and", "the", "in", "for", "inc", "ltd", "llc", "corp"}:
                company_tokens.add(tok)

    # Skills and their aliases (lowercased) to avoid duplicate entries in terms
    skill_words: Set[str] = set()
    for s in sorted_skills:
        skill_words.add(s.lower())
        for a in SKILL_ALIASES.get(s, []):
            skill_words.add(a.lower())

    unigram_counts: Dict[str, int] = {}
    bigram_counts: Dict[str, int] = {}

    for phrase in _extract_phrases(jd_text):
        # Strip possessive 's and split intra-word hyphens so hyphenated terms form clean bigrams
        cleaned_phrase = re.sub(r"'s\b", "", phrase.lower()).replace("-", " ")
        tokens = re.findall(r"[a-z0-9+#]+", cleaned_phrase)

        for t in tokens:
            unigram_counts[t] = unigram_counts.get(t, 0) + 1

        # Form bigrams ONLY from adjacent tokens within the same phrase
        for i in range(len(tokens) - 1):
            w1, w2 = tokens[i], tokens[i + 1]
            if w1 == w2:
                continue
            bg = f"{w1} {w2}"
            bigram_counts[bg] = bigram_counts.get(bg, 0) + 1

    scored_terms: Dict[str, float] = {}

    # Evaluate bigrams
    for bg, count in bigram_counts.items():
        if bg in skill_words:
            continue
        w1, w2 = bg.split(" ", 1)
        if w1.isdigit() or w2.isdigit() or len(w1) < 3 or len(w2) < 3:
            continue
        if w1 in company_tokens or w2 in company_tokens:
            continue
        if w1 in GENERIC_ROLE_WORDS or w2 in GENERIC_ROLE_WORDS:
            continue

        if bg in DOMAIN_TERMS:
            scored_terms[bg] = count * 2.5 + 1.0
        elif count >= 2:
            if w1 in STOPWORDS or w2 in STOPWORDS:
                continue
            if _is_verb_ish(w1) or _is_verb_ish(w2):
                continue
            scored_terms[bg] = count * 2.0

    # Evaluate unigrams: nouns-ish, freq >= 2, len >= 4, not stopword, not verb, not company/role
    for w, count in unigram_counts.items():
        if count < 2 or len(w) < 4 or w.isdigit():
            continue
        if w in skill_words or w in company_tokens or w in GENERIC_ROLE_WORDS:
            continue
        if w in STOPWORDS or w in NON_NOUN_JD_WORDS or _is_verb_ish(w):
            continue
        scored_terms[w] = float(count)

    cap = min(top_n, 12)
    ranked_terms = [
        term for term, _ in sorted(scored_terms.items(), key=lambda x: (-x[1], x[0]))[:cap]
    ]

    # Deduped "all"
    seen = set(s.lower() for s in sorted_skills)
    all_kws = list(sorted_skills)
    for t in ranked_terms:
        if t.lower() not in seen:
            seen.add(t.lower())
            all_kws.append(t)

    return {
        "skills": sorted_skills,
        "terms": ranked_terms,
        "all": all_kws,
    }
