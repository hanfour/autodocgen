#!/usr/bin/env python3
"""
把沒有有效擁有者的專案指定給某位使用者

Firestore 規則收緊後，只有 created_by 是自己、或 shared_with 裡有自己的
使用者讀得到專案。用 seed 腳本建立的專案，created_by 是 'system' 這類
不是真實使用者的值，規則部署後就沒有任何人看得到。

這支腳本會找出 created_by 不存在、或不是 Firebase Auth 使用者的專案，
把 created_by 改成指定的使用者 UID。其他欄位不會變動。

預設只列出會變更的專案，不會寫入。確認清單沒問題後，加上 --apply 才會寫入。

用法:
    # 只列出會變更的專案
    python scripts/assign_project_owner.py --owner-uid <UID>

    # 實際寫入
    python scripts/assign_project_owner.py --owner-uid <UID> --apply

選項:
    --project   Firebase 專案 ID（預設 autodocgen-prod）
    --database  Firestore 資料庫 ID（預設 autodocgen，和 firebase.json 一致；
                預設資料庫請用 "(default)"）

認證方式和其他腳本相同：先執行 gcloud auth application-default login。
"""

import argparse
import sys

try:
    import firebase_admin
    from firebase_admin import auth, credentials, firestore
except ImportError:
    print("❌ 錯誤: 需要安裝 firebase-admin")
    print("請執行: pip install firebase-admin")
    sys.exit(1)


def parse_args():
    parser = argparse.ArgumentParser(
        description="把沒有有效擁有者的專案指定給某位使用者（預設只列出，不寫入）"
    )
    parser.add_argument("--owner-uid", required=True, help="要成為擁有者的使用者 UID")
    parser.add_argument("--project", default="autodocgen-prod", help="Firebase 專案 ID")
    parser.add_argument("--database", default="autodocgen", help="Firestore 資料庫 ID")
    parser.add_argument("--apply", action="store_true", help="實際寫入；沒有這個參數時只列出")
    return parser.parse_args()


def init_firebase(project_id):
    try:
        firebase_admin.get_app()
    except ValueError:
        firebase_admin.initialize_app(
            credentials.ApplicationDefault(), {"projectId": project_id}
        )


def user_exists(uid, cache):
    """回傳這個 UID 是不是 Firebase Auth 裡的使用者。"""
    if not isinstance(uid, str) or not uid:
        return False
    if uid not in cache:
        try:
            auth.get_user(uid)
            cache[uid] = True
        except auth.UserNotFoundError:
            cache[uid] = False
        except ValueError:
            # UID 格式不合法（例如太長），一定不是使用者
            cache[uid] = False
    return cache[uid]


def find_projects_without_owner(db, cache):
    """找出 created_by 不存在或不是真實使用者的專案。"""
    orphaned = []
    total = 0
    for doc in db.collection("projects").stream():
        total += 1
        data = doc.to_dict() or {}
        created_by = data.get("created_by")
        if not user_exists(created_by, cache):
            orphaned.append((doc.reference, data.get("project_name", ""), created_by))
    return total, orphaned


def main():
    args = parse_args()
    init_firebase(args.project)

    cache = {}
    if not user_exists(args.owner_uid, cache):
        print(f"❌ 在 Firebase Auth 找不到 UID 為 {args.owner_uid} 的使用者，沒有變更任何資料")
        sys.exit(1)

    database_id = None if args.database == "(default)" else args.database
    db = firestore.client(database_id=database_id)

    total, orphaned = find_projects_without_owner(db, cache)
    print(f"專案總數: {total}")
    print(f"沒有有效擁有者的專案: {len(orphaned)}")
    for ref, name, created_by in orphaned:
        print(f"  - {ref.id}  {name}  (目前的 created_by: {created_by!r})")

    if not orphaned:
        print("✓ 沒有需要處理的專案")
        return

    if not args.apply:
        print("\n這次只列出清單，沒有寫入。確認後加上 --apply 再執行一次。")
        return

    for ref, _name, _created_by in orphaned:
        ref.update({"created_by": args.owner_uid})
    print(f"\n✓ 已把 {len(orphaned)} 個專案的 created_by 改成 {args.owner_uid}")


if __name__ == "__main__":
    main()
