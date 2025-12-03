import streamlit as st
import sqlite3
import pandas as pd
import plotly.graph_objects as go
import requests
import json
import os

# --- 1. 系統設定與參數 ---
st.set_page_config(page_title="溫度分布圖", layout="wide")
DB_NAME = "data.db"
API_KEY = "CWA-ED34BD2E-908B-4A2F-8FED-531027DD285A" # 您提供的 API Key
# 修正為正確的檔案下載 API 路徑
API_URL = "https://opendata.cwa.gov.tw/fileapi/v1/opendataapi/F-A0010-001"
LOCAL_FILE = "F-A0010-001.json"

# 定義大區域與縣市的對應關係
REGION_TO_COUNTIES = {
    "北部地區": ["基隆市", "臺北市", "新北市", "桃園市", "新竹市", "新竹縣", "苗栗縣"],
    "中部地區": ["臺中市", "彰化縣", "南投縣", "雲林縣", "嘉義市", "嘉義縣"],
    "南部地區": ["臺南市", "高雄市", "屏東縣"],
    "東北部地區": ["宜蘭縣"],
    "東部地區": ["花蓮縣"],
    "東南部地區": ["臺東縣"],
}

# 定義各縣市的中心座標 (微調以避免文字重疊)
COUNTY_COORDS = {
    "基隆市": {"lat": 25.13, "lon": 121.74},
    "臺北市": {"lat": 25.05, "lon": 121.55},
    "新北市": {"lat": 24.95, "lon": 121.65}, 
    "桃園市": {"lat": 24.95, "lon": 121.25},
    "新竹市": {"lat": 24.82, "lon": 120.97},
    "新竹縣": {"lat": 24.65, "lon": 121.10},
    "苗栗縣": {"lat": 24.50, "lon": 120.90},
    "臺中市": {"lat": 24.20, "lon": 120.75}, # 往海側移一點
    "彰化縣": {"lat": 24.00, "lon": 120.45},
    "南投縣": {"lat": 23.85, "lon": 120.95},
    "雲林縣": {"lat": 23.70, "lon": 120.35},
    "嘉義市": {"lat": 23.48, "lon": 120.45},
    "嘉義縣": {"lat": 23.40, "lon": 120.25}, 
    "臺南市": {"lat": 23.15, "lon": 120.30},
    "高雄市": {"lat": 22.80, "lon": 120.50},
    "屏東縣": {"lat": 22.50, "lon": 120.60},
    "宜蘭縣": {"lat": 24.65, "lon": 121.75},
    "花蓮縣": {"lat": 23.80, "lon": 121.50},
    "臺東縣": {"lat": 22.80, "lon": 121.10},
}

def get_connection():
    return sqlite3.connect(DB_NAME)

# --- 2. 資料處理核心 (ETL) ---
def init_db():
    conn = get_connection()
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS weekly_forecast (
            region TEXT,
            date TEXT,
            weather_desc TEXT,
            max_temp REAL,
            min_temp REAL,
            degree_day REAL,
            accumulated_temp REAL,
            PRIMARY KEY (region, date)
        )
    ''')
    conn.commit()
    conn.close()

def fetch_and_update_data():
    status_text = st.sidebar.empty()
    status_text.info("🚀 正在連線更新...")
    
    data = None
    
    try:
        params = {"Authorization": API_KEY, "format": "JSON"}
        response = requests.get(API_URL, params=params)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        if os.path.exists(LOCAL_FILE):
            try:
                with open(LOCAL_FILE, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except Exception:
                status_text.error("❌ 更新失敗")
                return
        else:
            status_text.error("❌ 更新失敗")
            return

    if data:
        try:
            conn = get_connection()
            c = conn.cursor()
            
            try:
                root = data['cwaopendata']['resources']['resource']['data']
            except KeyError:
                root = data['cwaopendata']['dataset']['resource']['data']

            weather_raw = root['agrWeatherForecasts']['weatherForecasts']['location']
            forecast_map = {}

            for loc in weather_raw:
                region = loc['locationName']
                if region not in forecast_map: forecast_map[region] = {}
                for item in loc['weatherElements']['Wx']['daily']:
                    forecast_map[region].setdefault(item['dataDate'], {})['weather_desc'] = item['weather']
                for item in loc['weatherElements']['MaxT']['daily']:
                    forecast_map[region][item['dataDate']]['max_temp'] = float(item['temperature'])
                for item in loc['weatherElements']['MinT']['daily']:
                    forecast_map[region][item['dataDate']]['min_temp'] = float(item['temperature'])

            for region, dates in forecast_map.items():
                for date, stats in dates.items():
                    c.execute('''
                        INSERT OR REPLACE INTO weekly_forecast 
                        (region, date, weather_desc, max_temp, min_temp, degree_day, accumulated_temp)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                    ''', (region, date, stats.get('weather_desc', ''), stats.get('max_temp', 0),
                        stats.get('min_temp', 0), 0, 0)) # 簡化寫入

            conn.commit()
            conn.close()
            status_text.success("✅ 更新完成")
            import time
            time.sleep(1)
            st.rerun()

        except Exception as e:
            status_text.error(f"解析錯誤: {e}")

# --- 3. 資料讀取 (Dashboard) - 擴充為縣市層級 ---
def expand_to_counties(df_regional):
    """將大區域資料擴展為各縣市資料"""
    if df_regional.empty:
        return pd.DataFrame()
    
    expanded_rows = []
    
    for _, row in df_regional.iterrows():
        broad_region = row['region']
        counties = REGION_TO_COUNTIES.get(broad_region, [])
        
        for county in counties:
            new_row = row.copy()
            new_row['county_name'] = county
            new_row['lat'] = COUNTY_COORDS.get(county, {}).get('lat')
            new_row['lon'] = COUNTY_COORDS.get(county, {}).get('lon')
            expanded_rows.append(new_row)
            
    return pd.DataFrame(expanded_rows)

def load_map_data(selected_date):
    """讀取單日資料並展開為縣市"""
    conn = get_connection()
    query = """
        SELECT region, max_temp, min_temp, weather_desc 
        FROM weekly_forecast 
        WHERE date = ?
    """
    df = pd.read_sql(query, conn, params=(selected_date,))
    conn.close()
    
    return expand_to_counties(df)

def get_available_dates():
    conn = get_connection()
    try:
        df = pd.read_sql("SELECT DISTINCT date FROM weekly_forecast ORDER BY date", conn)
        return df['date'].tolist()
    except:
        return []
    finally:
        conn.close()

# --- 4. 主介面設計 ---

# 自定義色階 (參考氣象署風格)
CUSTOM_COLORSCALE = [
    [0.0, "rgb(49, 54, 149)"],    # 深藍 (冷)
    [0.2, "rgb(69, 117, 180)"],   # 藍
    [0.4, "rgb(171, 217, 233)"],  # 淺藍
    [0.5, "rgb(255, 255, 191)"],  # 黃 (舒適)
    [0.7, "rgb(253, 174, 97)"],   # 橘
    [0.9, "rgb(244, 109, 67)"],   # 紅 (熱)
    [1.0, "rgb(165, 0, 38)"]      # 紫 (極熱)
]

# 側邊欄
with st.sidebar:
    st.title("🌡️ 溫度分布圖")
    
    dates = get_available_dates()
    if not dates:
        st.warning("無資料，請更新")
        if st.button("立即更新資料"):
            init_db()
            fetch_and_update_data()
        st.stop()
    
    # 日期選擇
    selected_date = st.selectbox("選擇日期", dates)
    
    st.divider()
    
    # 顯示設定
    show_value = st.toggle("顯示數值標籤", value=True)
    st.caption("開啟後可直接看到溫度與縣市")

    st.divider()
    if st.button("🔄 更新氣象資料"):
        fetch_and_update_data()

# 主畫面
st.subheader(f"📅 {selected_date} 全臺溫度預報")

map_data = load_map_data(selected_date)

if not map_data.empty:
    fig = go.Figure()
    
    # 準備資料
    lat_list = map_data['lat'].tolist()
    lon_list = map_data['lon'].tolist()
    temp_list = map_data['max_temp'].tolist()
    
    # 建立標籤文字：模仿氣象署，數字大一點，縣市小一點
    text_list = [f"<b>{float(t):.1f}</b><br><span style='font-size:10px'>{name}</span>" for t, name in zip(temp_list, map_data['county_name'])]
    
    hover_list = (map_data['county_name'] + "<br>天氣: " + map_data['weather_desc'] + "<br>氣溫: " + map_data['min_temp'].astype(str) + "-" + map_data['max_temp'].astype(str) + "°C").tolist()

    # --- 圖層 1: 模擬熱力暈染 (Density Mapbox) ---
    # 使用 Densitymapbox 來模擬內插效果，radius 設大一點讓顏色暈開
    fig.add_trace(go.Densitymapbox(
        lat=lat_list,
        lon=lon_list,
        z=temp_list,
        radius=40, # 暈染半徑
        colorscale=CUSTOM_COLORSCALE,
        zmin=10, zmax=35,
        opacity=0.6, # 半透明，讓底圖稍微透出來
        showscale=False, # 不顯示這個圖層的 colorbar，統一用 scatter 的
        hoverinfo='skip'
    ))

    # --- 圖層 2: 溫度圓點 (Markers) ---
    fig.add_trace(go.Scattermapbox(
        lat=lat_list,
        lon=lon_list,
        mode='markers', 
        marker=go.scattermapbox.Marker(
            size=12, 
            color=temp_list,
            colorscale=CUSTOM_COLORSCALE,
            cmin=10, cmax=35,
            showscale=True, # 顯示色階條
            colorbar=dict(
                title=dict(text="攝氏(℃)", side="right"),
                x=1.02 # 移到右側
            )
        ),
        hoverinfo='text',
        hovertext=hover_list,
        name='溫度圓點'
    ))

    # --- 圖層 3: 文字標籤 (Text Labels) ---
    if show_value:
        fig.add_trace(go.Scattermapbox(
            lat=lat_list,
            lon=lon_list,
            mode='text',
            text=text_list,
            textfont=dict(size=14, color='black', family="Arial"), 
            textposition="top center", 
            hoverinfo='skip'
        ))

    fig.update_layout(
        mapbox_style="carto-positron", # 乾淨底圖
        mapbox=dict(center=dict(lat=23.7, lon=121.0), zoom=7.0),
        margin={"r":0,"t":0,"l":0,"b":0},
        height=800,
        showlegend=False
    )
    
    st.plotly_chart(fig, use_container_width=True)

    # 顯示數據表格
    with st.expander("查看詳細列表"):
        st.dataframe(
            map_data[['county_name', 'weather_desc', 'min_temp', 'max_temp']].sort_values('max_temp', ascending=False),
            hide_index=True,
            column_config={
                "county_name": "縣市",
                "weather_desc": "天氣現象",
                "min_temp": "最低溫 (℃)",
                "max_temp": "最高溫 (℃)"
            }
        )

else:
    st.info("無此日期的地圖資料。")