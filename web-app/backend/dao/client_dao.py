import json
import os
import re
import unicodedata

from vo.client_vo import ClientVO


CLIENTS_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "clients")


class ClientDAO:
    def __init__(self, clients_dir: str = CLIENTS_DIR):
        self.clients_dir = os.path.abspath(clients_dir)

    def list_clients(self) -> list[ClientVO]:
        clients = []
        for folder in sorted(os.listdir(self.clients_dir)):
            metadata_path = os.path.join(self.clients_dir, folder, "metadata.json")
            if os.path.isfile(metadata_path):
                with open(metadata_path, encoding="utf-8") as f:
                    data = json.load(f)
                clients.append(ClientVO(
                    id=folder,
                    name=data["name"],
                    email=data["email"],
                    advisor_name=data["advisor_name"],
                    advisor_phone=data.get("advisor_phone", ""),
                ))
        return clients

    def get_client(self, client_id: str) -> ClientVO:
        metadata_path = os.path.join(self.clients_dir, client_id, "metadata.json")
        if not os.path.isfile(metadata_path):
            raise FileNotFoundError(f"Client '{client_id}' not found.")
        with open(metadata_path, encoding="utf-8") as f:
            data = json.load(f)
        return ClientVO(
            id=client_id,
            name=data["name"],
            email=data["email"],
            advisor_name=data["advisor_name"],
                    advisor_phone=data.get("advisor_phone", ""),
        )

    def get_client_files(self, client_id: str) -> dict[str, str]:
        data_dir = os.path.join(self.clients_dir, client_id, "data")
        file_map = {
            "portfolio_text":    "portfolio.txt",
            "risk_profile_text": "risk_profile.txt",
            "macro_text":        "macro_analysis.txt",
            "dividend_csv":      "dividend_data.csv",
            "profitability_csv": "profitability_calc.csv",
        }
        result = {}
        for key, filename in file_map.items():
            path = os.path.join(data_dir, filename)
            with open(path, encoding="utf-8") as f:
                result[key] = f.read()
        return result

    # ------------------------------------------------------------ new client
    FILE_NAMES = ["portfolio.txt", "risk_profile.txt", "macro_analysis.txt",
                  "dividend_data.csv", "profitability_calc.csv"]
    # keywords to recognize a file whose name is not exactly the expected one
    FILE_HINTS = {
        "portfolio.txt": ("portfolio", "carteira", "extrato", "posic"),
        "risk_profile.txt": ("risk", "perfil", "suitability"),
        "macro_analysis.txt": ("macro",),
        "dividend_data.csv": ("dividend", "dividendo"),
        "profitability_calc.csv": ("profitab", "rentab", "preco", "price"),
    }

    @staticmethod
    def slugify(name: str) -> str:
        s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        return re.sub(r"[^a-z0-9]+", "-", s).strip("-")

    def match_files(self, uploads: dict[str, bytes]) -> tuple[dict[str, bytes], list[str]]:
        """Maps uploaded file names to the 5 expected names. Returns (matched, missing)."""
        matched: dict[str, bytes] = {}
        for target in self.FILE_NAMES:
            ext = target.rsplit(".", 1)[1]
            for name, data in uploads.items():
                low = self.slugify(name.rsplit(".", 1)[0])
                if name.lower() == target or (
                    name.lower().endswith("." + ext) and any(h in low for h in self.FILE_HINTS[target])
                ):
                    matched[target] = data
                    break
        return matched, [f for f in self.FILE_NAMES if f not in matched]

    def create_client(self, name: str, email: str, advisor_name: str, files: dict[str, bytes],
                      advisor_phone: str = "") -> ClientVO:
        client_id = self.slugify(name)
        if not client_id:
            raise ValueError("Nome inválido.")
        folder = os.path.join(self.clients_dir, client_id)
        if os.path.exists(folder):
            raise FileExistsError(f"Já existe um cliente com o id '{client_id}'.")
        os.makedirs(os.path.join(folder, "data"))
        with open(os.path.join(folder, "metadata.json"), "w", encoding="utf-8") as f:
            json.dump({"name": name, "email": email, "advisor_name": advisor_name, "advisor_phone": advisor_phone}, f, ensure_ascii=False, indent=2)
        for fname, data in files.items():
            with open(os.path.join(folder, "data", fname), "wb") as f:
                f.write(data)
        return self.get_client(client_id)
