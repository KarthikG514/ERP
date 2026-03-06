import os
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv()

SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SHEETS_CREDENTIALS_FILE", "credentials.json")
SHEET_ID = os.getenv("GOOGLE_SHEET_ID", "YOUR_GOOGLE_SHEET_ID")

class SheetsService:
    def __init__(self):
        self.service = None
        self.is_mock = False
        try:
            if os.path.exists(SERVICE_ACCOUNT_FILE):
                creds = Credentials.from_service_account_file(
                    SERVICE_ACCOUNT_FILE, scopes=SCOPES)
                self.service = build('sheets', 'v4', credentials=creds)
                print("Google Sheets initialized.")
            else:
                self.is_mock = True
                print("Google Sheets service account not found, using mock data for hackathon demo.")
        except Exception as e:
            self.is_mock = True
            print(f"Failed to init sheets, using mock data: {e}")

    def get_sheet_data(self, range_name):
        if self.is_mock:
            return self.get_mock_data(range_name)

        try:
            sheet = self.service.spreadsheets()
            result = sheet.values().get(spreadsheetId=SHEET_ID, range=range_name).execute()
            values = result.get('values', [])
            if not values:
                return []
            
            headers = values[0]
            data = []
            for row in values[1:]:
                # Create dict from headers and row
                item = {headers[i].lower().replace(" ", "_"): (row[i] if i < len(row) else "") for i in range(len(headers))}
                data.append(item)
            return data
        except Exception as e:
            print(f"Error fetching sheet {range_name}: {e}")
            return self.get_mock_data(range_name)

    def get_mock_data(self, sheet_name):
        # Fallback dummy data corresponding to expected schema
        if "Production" in sheet_name:
            return [
                {"product": "Widget A", "quantity": "1000", "production_days": "4", "machine_available": "Yes"},
                {"product": "Widget B", "quantity": "500", "production_days": "2", "machine_available": "No"}
            ]
        elif "Inventory" in sheet_name:
            return [
                {"material": "Steel", "available_qty": "800", "required_qty": "1000", "supplier": "SteelCo"},
                {"material": "Plastic", "available_qty": "2000", "required_qty": "1500", "supplier": "PlastInc"}
            ]
        elif "Manufacturing" in sheet_name:
            return [
                {"machine": "M1", "capacity": "500", "current_load": "600", "production_time": "10"},
                {"machine": "M2", "capacity": "1000", "current_load": "500", "production_time": "5"}
            ]
        elif "Delivery" in sheet_name:
            return [
                {"order_id": "ORD-1", "destination": "NY", "delivery_days": "3", "transport": "Truck"},
                {"order_id": "ORD-2", "destination": "LA", "delivery_days": "7", "transport": "Train"}
            ]
        return []

sheets_service = SheetsService()

def get_production_data():
    return sheets_service.get_sheet_data('Production!A1:D100')

def get_inventory_data():
    return sheets_service.get_sheet_data('Inventory!A1:D100')

def get_manufacturing_data():
    return sheets_service.get_sheet_data('Manufacturing!A1:D100')

def get_delivery_data():
    return sheets_service.get_sheet_data('Delivery!A1:D100')
