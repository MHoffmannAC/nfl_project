import shutil
import time
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from groq import Groq
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from sources.sql import create_sql_engine, query_db, text
from streamlit_server_state import no_rerun, server_state, server_state_lock
from webdriver_manager.chrome import ChromeDriverManager, ChromeType

import streamlit as st

sql_engine = create_sql_engine()

st.title("Memes from nflmemes_ig 'explained' by an AI", anchor=False)
st.subheader(
    "We let an AI 'explain' to us the latest memes from nflmemes_ig. Let's see whether artificial intelligence gets the jokes...",
    anchor=False,
)

if "memes" not in server_state:
    with no_rerun, server_state_lock["memes"]:
        server_state["memes"] = [
            {"src": i["src"], "alt": i["alt"], "ai": i["ai"]}
            for i in query_db(sql_engine, "SELECT * FROM memes;")
        ]


def get_image_caption(image_url: str, caption: str) -> str:
    client = Groq(api_key=st.secrets["GROQ_TOKEN"])
    completion = client.chat.completions.create(
        model="meta-llama/llama-4-scout-17b-16e-instruct",
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"The image shows an NFL related meme. The related caption on instagram was {caption} Please explain the meme.",
                    },
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            },
        ],
        temperature=1,
        max_tokens=1024,
        top_p=1,
        stream=False,
        stop=None,
    )
    return completion.choices[0].message.content


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    return parsed.path.split("/")[-1]


@st.cache_resource(show_spinner=False)
def get_driver() -> webdriver.Chrome:
    # Streamlit Cloud installs chromium from packages.txt; locally use regular Chrome.
    chrome_type = (
        ChromeType.CHROMIUM
        if shutil.which("chromium") or shutil.which("chromium-browser")
        else ChromeType.GOOGLE
    )
    return webdriver.Chrome(
        service=Service(ChromeDriverManager(chrome_type=chrome_type).install()),
        options=options,
    )


try:
    options = Options()
    options.add_argument("--disable-gpu")
    options.add_argument("--headless")

    driver = get_driver()

    username = "nflmemes_ig"
    url = f"https://www.instagram.com/{username}/"

    driver.get(url)

    time.sleep(5)

    for _ in range(3):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        time.sleep(3)

    soup = BeautifulSoup(driver.page_source, "html.parser")
    driver.quit()

    for container in soup.find_all("div", class_="_aagv"):
        img = container.find("img")
        if img and img.get("src"):
            src = img["src"]
            alt = img.get("alt", "")
            # if not normalize_url(src) in [normalize_url(i['src']) for i in server_state["memes"]]:
            if src not in [i["src"] for i in server_state["memes"]]:
                ai = get_image_caption(src, alt)
                with no_rerun, server_state_lock["memes"]:
                    server_state["memes"].append({"src": src, "alt": alt, "ai": ai})
                with sql_engine.connect() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO memes (src, alt, ai) VALUES (:src, :alt, :ai)",
                        ),
                        {"src": src, "alt": alt, "ai": ai},
                    )
                    conn.commit()

except Exception:
    driver = get_driver()
    driver.quit()

for i in range(min(10, len(server_state["memes"]))):
    placeholder = st.empty()
    try:
        img_data = requests.get(server_state["memes"][-i]["src"], timeout=10).content
        cols = st.columns([1, 2])
        cols[0].image(img_data, width=300)
        cols[1].text(server_state["memes"][-i]["ai"])
        placeholder.divider()
    except Exception:
        placeholder.empty()
