import json
import os
import uuid
from datetime import datetime, timezone

import streamlit as st

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "coffee_recipes.json")


# ---------------------------------------------------------------------------
# Data layer (mirrors getRecipes/saveRecipes/normalizeRecipe from script.js).
# The JSON file on disk plays the role localStorage played in the browser
# version: it's the single source of truth, read fresh on every render.
# ---------------------------------------------------------------------------

def generate_id():
    return f"recipe_{int(datetime.now().timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"


def create_empty_recipe():
    now = datetime.now(timezone.utc).isoformat()
    return {
        "id": generate_id(),
        "title": "",
        "bean": "",
        "grindSize": "",
        "coffeeAmount": {"value": None, "unit": "g"},
        "waterAmount": {"value": None, "unit": "g"},
        "waterTemp": {"value": None, "unit": "°C"},
        "extractionSteps": [],
        "totalExtractionSec": 0,
        "notes": "",
        "createdAt": now,
        "updatedAt": now,
    }


def normalize_recipe(raw):
    base = create_empty_recipe()
    safe = raw if isinstance(raw, dict) else {}
    merged = {**base, **safe}
    merged["coffeeAmount"] = {**base["coffeeAmount"], **(safe.get("coffeeAmount") or {})}
    merged["waterAmount"] = {**base["waterAmount"], **(safe.get("waterAmount") or {})}
    merged["waterTemp"] = {**base["waterTemp"], **(safe.get("waterTemp") or {})}
    steps = safe.get("extractionSteps")
    merged["extractionSteps"] = steps if isinstance(steps, list) else []
    return merged


def get_recipes():
    if not os.path.exists(DATA_FILE):
        return []
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            parsed = json.load(f)
        if not isinstance(parsed, list):
            return []
        return [normalize_recipe(r) for r in parsed]
    except (json.JSONDecodeError, OSError):
        return []


def save_recipes(recipes):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(recipes, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# Time helpers (parseTimeToSec / formatSecToTime).
# ---------------------------------------------------------------------------

def parse_time_to_sec(text):
    trimmed = (text or "").strip()
    if not trimmed:
        return 0
    parts = trimmed.split(":")
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0
    if len(nums) == 1:
        return nums[0]
    return nums[0] * 60 + nums[1]


def format_sec_to_time(total_sec):
    sec = max(0, total_sec or 0)
    m = sec // 60
    s = sec % 60
    return f"{m}:{s:02d}"


def to_float_or_none(value):
    return None if value is None else float(value)


# ---------------------------------------------------------------------------
# Extraction step helpers (addStep/removeStep/moveStep/renumberSteps).
# ---------------------------------------------------------------------------

def add_step(recipe):
    recipe["extractionSteps"].append(
        {"order": len(recipe["extractionSteps"]) + 1, "elapsedSec": 0, "label": "", "waterTo": None}
    )


def renumber_steps(recipe):
    for i, step in enumerate(recipe["extractionSteps"]):
        step["order"] = i + 1


def remove_step(recipe, index):
    recipe["extractionSteps"].pop(index)
    renumber_steps(recipe)


def move_step(recipe, index, direction):
    steps = recipe["extractionSteps"]
    target = index + direction
    if target < 0 or target >= len(steps):
        return
    steps[index], steps[target] = steps[target], steps[index]
    renumber_steps(recipe)


def total_extraction_sec(recipe):
    return max((step.get("elapsedSec", 0) or 0 for step in recipe["extractionSteps"]), default=0)


def clear_step_widget_state(recipe_id):
    prefixes = (f"step_time_{recipe_id}_", f"step_label_{recipe_id}_", f"step_water_{recipe_id}_")
    for key in list(st.session_state.keys()):
        if key.startswith(prefixes):
            del st.session_state[key]


# ---------------------------------------------------------------------------
# Validation (validateRecipe).
# ---------------------------------------------------------------------------

def validate_recipe(recipe):
    errors = []
    if not recipe["title"]:
        errors.append("레시피 제목을 입력해주세요.")
    if not recipe["bean"]:
        errors.append("사용 원두를 입력해주세요.")
    if not recipe["grindSize"]:
        errors.append("분쇄도를 입력해주세요.")
    if recipe["coffeeAmount"]["value"] is None:
        errors.append("원두량을 입력해주세요.")
    if recipe["waterAmount"]["value"] is None:
        errors.append("물양을 입력해주세요.")
    if recipe["waterTemp"]["value"] is None:
        errors.append("물 온도를 입력해주세요.")
    if len(recipe["extractionSteps"]) == 0:
        errors.append("추출 단계를 한 개 이상 추가해주세요.")
    return errors


# ---------------------------------------------------------------------------
# List-view actions (duplicateRecipe / deleteRecipe).
# ---------------------------------------------------------------------------

def duplicate_recipe(recipe_id):
    recipes = get_recipes()
    original = next((r for r in recipes if r["id"] == recipe_id), None)
    if original is None:
        return
    now = datetime.now(timezone.utc).isoformat()
    copy = json.loads(json.dumps(original))
    copy["id"] = generate_id()
    copy["title"] = f"{original['title']} (복제)"
    copy["createdAt"] = now
    copy["updatedAt"] = now
    recipes.append(copy)
    save_recipes(recipes)
    st.toast("레시피를 복제했습니다.")


def delete_recipe(recipe_id):
    recipes = [r for r in get_recipes() if r["id"] != recipe_id]
    save_recipes(recipes)
    st.toast("레시피를 삭제했습니다.")


def apply_import(uploaded_file):
    try:
        imported = json.loads(uploaded_file.getvalue().decode("utf-8"))
        if not isinstance(imported, list):
            raise ValueError("배열이 아님")
    except (json.JSONDecodeError, ValueError, UnicodeDecodeError):
        st.error("올바른 레시피 JSON 파일이 아닙니다.")
        return

    existing = get_recipes()
    by_id = {r["id"]: r for r in existing}
    for r in imported:
        if isinstance(r, dict) and r.get("id"):
            by_id[r["id"]] = r
    save_recipes(list(by_id.values()))
    st.toast(f"{len(imported)}개의 레시피를 가져왔습니다.")
    st.rerun()


# ---------------------------------------------------------------------------
# Rendering: extraction steps editor (renderSteps).
# ---------------------------------------------------------------------------

def render_steps_editor(recipe):
    rid = recipe["id"]
    steps = recipe["extractionSteps"]

    for i, step in enumerate(steps):
        cols = st.columns([0.5, 1.1, 2.6, 1.4, 0.4, 0.4, 0.4])
        cols[0].markdown(f"**{i + 1}**")

        time_val = cols[1].text_input(
            "시간", value=format_sec_to_time(step.get("elapsedSec", 0)),
            key=f"step_time_{rid}_{i}", placeholder="0:30", label_visibility="collapsed",
        )
        label_val = cols[2].text_input(
            "단계명", value=step.get("label", ""),
            key=f"step_label_{rid}_{i}", placeholder="단계명 (예: 블루밍)", label_visibility="collapsed",
        )
        water_val = cols[3].number_input(
            "누적 물량", value=to_float_or_none(step.get("waterTo")), min_value=0.0, step=1.0,
            key=f"step_water_{rid}_{i}", placeholder="누적 물량(g)", label_visibility="collapsed",
        )

        step["elapsedSec"] = parse_time_to_sec(time_val)
        step["label"] = label_val
        step["waterTo"] = water_val

        if cols[4].button("↑", key=f"step_up_{rid}_{i}"):
            move_step(recipe, i, -1)
            clear_step_widget_state(rid)
            st.rerun()
        if cols[5].button("↓", key=f"step_down_{rid}_{i}"):
            move_step(recipe, i, 1)
            clear_step_widget_state(rid)
            st.rerun()
        if cols[6].button("✕", key=f"step_remove_{rid}_{i}"):
            remove_step(recipe, i)
            clear_step_widget_state(rid)
            st.rerun()

    if st.button("+ 단계 추가", key=f"step_add_{rid}"):
        add_step(recipe)
        st.rerun()


# ---------------------------------------------------------------------------
# List view (showListView / renderRecipeList).
# ---------------------------------------------------------------------------

def render_recipe_card(recipe):
    with st.container(border=True):
        col_main, col_dup, col_del = st.columns([5, 1, 1])

        with col_main:
            if st.button(recipe["title"] or "(제목 없음)", key=f"open_{recipe['id']}"):
                st.session_state.current_recipe = json.loads(json.dumps(recipe))
                st.session_state.view = "form"
                st.rerun()
            if recipe["bean"]:
                st.caption(recipe["bean"])
            coffee = (
                f"{recipe['coffeeAmount']['value']}{recipe['coffeeAmount']['unit']}"
                if recipe["coffeeAmount"]["value"] is not None else "-"
            )
            water = (
                f"{recipe['waterAmount']['value']}{recipe['waterAmount']['unit']}"
                if recipe["waterAmount"]["value"] is not None else "-"
            )
            updated = recipe["updatedAt"][:10]
            st.caption(f"{coffee} : {water}  ·  {updated}")

        with col_dup:
            if st.button("복제", key=f"dup_{recipe['id']}", use_container_width=True):
                duplicate_recipe(recipe["id"])
                st.rerun()

        with col_del:
            if st.session_state.get("confirm_delete_id") == recipe["id"]:
                if st.button("확인?", key=f"confirm_del_{recipe['id']}", type="primary", use_container_width=True):
                    delete_recipe(recipe["id"])
                    st.session_state.confirm_delete_id = None
                    st.rerun()
            else:
                if st.button("삭제", key=f"del_{recipe['id']}", use_container_width=True):
                    st.session_state.confirm_delete_id = recipe["id"]
                    st.rerun()


def show_list_view():
    st.title("☕ 커피 레시피")
    st.caption("새로고침해도 사라지지 않는 나의 추출 노트")

    col_search, col_new = st.columns([4, 1.3])
    with col_search:
        query = st.text_input(
            "검색", key="search_query", placeholder="제목 또는 원두로 검색", label_visibility="collapsed",
        )
    with col_new:
        if st.button("+ 새 레시피", type="primary", use_container_width=True):
            st.session_state.current_recipe = create_empty_recipe()
            st.session_state.view = "form"
            st.rerun()

    col_export, col_import = st.columns(2)
    with col_export:
        st.download_button(
            "내보내기",
            data=json.dumps(get_recipes(), ensure_ascii=False, indent=2),
            file_name="coffee-recipes-backup.json",
            mime="application/json",
            use_container_width=True,
        )
    with col_import:
        with st.popover("가져오기", use_container_width=True):
            uploaded = st.file_uploader("레시피 백업 JSON 파일", type=["json"], key="import_uploader")
            if uploaded is not None and st.button("적용", key="import_apply"):
                apply_import(uploaded)

    st.divider()

    all_recipes = get_recipes()
    q = query.strip().lower()
    recipes = (
        [r for r in all_recipes if q in r["title"].lower() or q in r["bean"].lower()]
        if q else all_recipes
    )

    if not recipes:
        if not all_recipes:
            st.info('아직 저장된 레시피가 없어요.\n\n"새 레시피"를 눌러 첫 레시피를 기록해보세요.')
        else:
            st.info(f'"{query.strip()}"에 대한 검색 결과가 없어요.')
        return

    for recipe in recipes:
        render_recipe_card(recipe)


# ---------------------------------------------------------------------------
# Form view (showFormView / readFormIntoRecipe / submit handler).
# ---------------------------------------------------------------------------

def show_form_view():
    recipe = st.session_state.current_recipe
    rid = recipe["id"]

    if st.button("← 목록으로", key="back_btn"):
        st.session_state.view = "list"
        st.session_state.current_recipe = None
        st.rerun()

    st.header("레시피 수정" if recipe["title"] else "새 레시피")

    st.subheader("기본 정보")
    title = st.text_input("레시피 제목 *", value=recipe["title"], key=f"title_{rid}", placeholder="에티오피아 예가체프 V60")
    bean = st.text_input("사용 원두 *", value=recipe["bean"], key=f"bean_{rid}", placeholder="에티오피아 예가체프, 라이트 로스트")
    grind = st.text_input("분쇄도 *", value=recipe["grindSize"], key=f"grind_{rid}", placeholder="코만단테 22클릭")

    st.subheader("레시피 값")
    c1, c2, c3 = st.columns(3)
    with c1:
        coffee_amount = st.number_input(
            "원두량 * (g)", value=to_float_or_none(recipe["coffeeAmount"]["value"]),
            min_value=0.0, step=0.1, placeholder="18", key=f"coffee_{rid}",
        )
    with c2:
        water_amount = st.number_input(
            "물양 *", value=to_float_or_none(recipe["waterAmount"]["value"]),
            min_value=0.0, step=1.0, placeholder="280", key=f"water_{rid}",
        )
        water_unit = st.selectbox(
            "단위", ["g", "ml"], index=(0 if recipe["waterAmount"]["unit"] == "g" else 1), key=f"waterunit_{rid}",
        )
    with c3:
        water_temp = st.number_input(
            "물 온도 * (°C)", value=to_float_or_none(recipe["waterTemp"]["value"]),
            min_value=0.0, step=1.0, placeholder="92", key=f"temp_{rid}",
        )

    steps_header = st.empty()
    st.caption("단계를 순서대로 추가하고, 필요하면 ↑↓로 순서를 바꿔주세요.")
    render_steps_editor(recipe)

    total = total_extraction_sec(recipe)
    recipe["totalExtractionSec"] = total
    total_label = f"(총 {format_sec_to_time(total)})" if recipe["extractionSteps"] else ""
    steps_header.subheader(f"추출 단계 {total_label}")

    st.subheader("비고")
    notes = st.text_area(
        "비고", value=recipe["notes"], key=f"notes_{rid}", label_visibility="collapsed",
        placeholder="산미 살짝 강함, 다음엔 1클릭 굵게",
    )

    col_save, col_cancel = st.columns(2)
    save_clicked = col_save.button("저장", type="primary", use_container_width=True, key=f"save_{rid}")
    cancel_clicked = col_cancel.button("취소", use_container_width=True, key=f"cancel_{rid}")

    if save_clicked:
        recipe["title"] = title.strip()
        recipe["bean"] = bean.strip()
        recipe["grindSize"] = grind.strip()
        recipe["coffeeAmount"] = {"value": coffee_amount, "unit": "g"}
        recipe["waterAmount"] = {"value": water_amount, "unit": water_unit}
        recipe["waterTemp"] = {"value": water_temp, "unit": "°C"}
        recipe["notes"] = notes.strip()

        errors = validate_recipe(recipe)
        if errors:
            for e in errors:
                st.error(e)
        else:
            recipe["updatedAt"] = datetime.now(timezone.utc).isoformat()
            recipes = get_recipes()
            idx = next((i for i, r in enumerate(recipes) if r["id"] == recipe["id"]), -1)
            if idx == -1:
                recipes.append(recipe)
            else:
                recipes[idx] = recipe
            save_recipes(recipes)
            st.session_state.view = "list"
            st.session_state.current_recipe = None
            st.toast("레시피를 저장했습니다.")
            st.rerun()

    if cancel_clicked:
        st.session_state.view = "list"
        st.session_state.current_recipe = None
        st.rerun()


# ---------------------------------------------------------------------------
# Entry point.
# ---------------------------------------------------------------------------

def main():
    st.set_page_config(page_title="커피 레시피 기록", page_icon="☕", layout="centered")

    if "view" not in st.session_state:
        st.session_state.view = "list"
    if "current_recipe" not in st.session_state:
        st.session_state.current_recipe = None
    if "confirm_delete_id" not in st.session_state:
        st.session_state.confirm_delete_id = None

    if st.session_state.view == "form" and st.session_state.current_recipe is not None:
        show_form_view()
    else:
        show_list_view()


if __name__ == "__main__":
    main()
