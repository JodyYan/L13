import streamlit as st
import sqlite3
import pandas as pd
import plotly.express as px
import requests
import json
import os

# --- 設定與金鑰 ---
st.set_page_config(page_title="農業氣象與作物儀表板", layout="wide")
DB_NAME = "data.db"
API_KEY = "CWA-ED34BD2E-908B-4A2F-8FED-531027DD285A"  # 使用者提供的 API Key
API_URL = "https://opendata.cwa.gov.tw/api/v1/rest/datastore/F-A0010-001"

def get_connection():
    """建立資料庫連線"""
    return sqlite3.connect(DB_NAME)

# --- 資料更新 (ETL) 功能 ---
def init_db():
    """初始化資料庫表格"""
    conn = get_connection()
    c = conn.cursor()
    # 建立每週預報表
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
    # 建立水稻統計表
    c.execute('''
        CREATE TABLE IF NOT EXISTS rice_statistics (
            region TEXT,
            crop_breed TEXT,
            stat_type TEXT,
            stage_desc TEXT,
            growing_days INTEGER,
            accumulated_temp REAL,
            start_date TEXT,
            end_date TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    conn.commit()
    conn.close()

def fetch_and_update_data():
    """從 API 抓取並更新資料庫"""
    status_text = st.empty()
    status_text.info("正在連線至中央氣象署 API...")
    
    try:
        # 1. 抓取資料
        params = {"Authorization": API_KEY, "format": "JSON"}
        response = requests.get(API_URL, params=params)
        response.raise_for_status()
        data = response.json()
        status_text.success("成功取得資料，正在寫入資料庫...")
        
        # 2. 解析並儲存
        conn = get_connection()
        c = conn.cursor()
        root = data['cwaopendata']['resources']['resource']['data']
        
        # --- 處理天氣預報 ---
        weather_raw = root['agrWeatherForecasts']['weatherForecasts']['location']
        agr_raw = root['agrWeatherForecasts']['agrAdvices']['agrForecasts']['location']
        forecast_map = {}

        for loc in weather_raw:
            region = loc['locationName']
            if region not in forecast_map: forecast_map[region] = {}
            # Wx, MaxT, MinT
            for item in loc['weatherElements']['Wx']['daily']:
                forecast_map[region].setdefault(item['dataDate'], {})['weather_desc'] = item['weather']
            for item in loc['weatherElements']['MaxT']['daily']:
                forecast_map[region][item['dataDate']]['max_temp'] = float(item['temperature'])
            for item in loc['weatherElements']['MinT']['daily']:
                forecast_map[region][item['dataDate']]['min_temp'] = float(item['temperature'])

        for loc in agr_raw:
            region = loc['locationName']
            for item in loc['weatherElements']['daily']:
                date = item['dataDate']
                if region in forecast_map and date in forecast_map[region]:
                    forecast_map[region][date]['degree_day'] = float(item['degreeDay'])
                    forecast_map[region][date]['accumulated_temp'] = float(item['accumulatedTemperature'])

        for region, dates in forecast_map.items():
            for date, stats in dates.items():
                c.execute('''
                    INSERT OR REPLACE INTO weekly_forecast 
                    (region, date, weather_desc, max_temp, min_temp, degree_day, accumulated_temp)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                ''', (region, date, stats.get('weather_desc', ''), stats.get('max_temp', 0),
                      stats.get('min_temp', 0), stats.get('degree_day', 0), stats.get('accumulated_temp', 0)))

        # --- 處理水稻統計 ---
        c.execute("DELETE FROM rice_statistics") # 清除舊資料
        rice_data = root['agrWeatherForecasts']['cropStatistics']['crop']
        crop_name = rice_data['cropName']
        
        for loc in rice_data['location']:
            region = loc['locationName']
            breed = loc['cropBreed']
            stats = loc['statistics']
            
            # 15年平均
            avg_15 = stats.get('fifteenYears', {})
            for period in avg_15.get('timePeriod', []):
                c.execute('''
                    INSERT INTO rice_statistics (region, crop_breed, stat_type, stage_desc, growing_days, accumulated_temp)
                    VALUES (?, ?, ?, ?, ?, ?)
                ''', (region, breed, '15_year_avg', period['description'], int(period['growingDays']), float(period['accumulatedTemperature'])))
            
            # 本年度
            this_year = stats.get('thisYear', {})
            ty_period = this_year.get('timePeriod', {})
            if ty_period:
                c.execute('''
                    INSERT INTO rice_statistics (region, crop_breed, stat_type, stage_desc, growing_days, accumulated_temp, start_date, end_date)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (region, breed, 'this_year', ty_period['description'], int(ty_period['growingDays']), float(ty_period['accumulatedTemperature']), ty_period.get('startDate'), ty_period.get('endDate')))

        conn.commit()
        conn.close()
        status_text.success("✅ 資料庫更新完成！請重新整理頁面。")
        st.rerun() # 重新整理以顯示新資料

    except Exception as e:
        status_text.error(f"❌ 更新失敗: {e}")

# --- 資料讀取函式 (Dashboard 用) ---
def load_regions():
    """讀取所有可用地區"""
    init_db() # 確保資料庫存在
    conn = get_connection()
    try:
        df = pd.read_sql("SELECT DISTINCT region FROM weekly_forecast", conn)
        return df['region'].tolist()
    except Exception:
        return []
    finally:
        conn.close()

def load_forecast(region):
    """讀取特定地區的天氣預報"""
    conn = get_connection()
    query = """
        SELECT date, weather_desc, max_temp, min_temp, degree_day, accumulated_temp 
        FROM weekly_forecast 
        WHERE region = ? 
        ORDER BY date ASC
    """
    df = pd.read_sql(query, conn, params=(region,))
    conn.close()
    return df

def load_rice_stats():
    """讀取水稻作物統計數據"""
    conn = get_connection()
    try:
        query = "SELECT * FROM rice_statistics"
        df = pd.read_sql(query, conn)
        return df
    except Exception:
        return pd.DataFrame()
    finally:
        conn.close()

# --- 主儀表板介面 ---
st.title("🌾 農業氣象與作物生長儀表板")
st.markdown("資料來源：中央氣象署 (CWA) - Dataset F-A0010-001")

# 側邊欄控制
with st.sidebar:
    st.header("⚙️ 設定與更新")
    st.info(f"API Key: {API_KEY[:4]}****{API_KEY[-4:]}")
    if st.button("🔄 立即從 API 更新資料"):
        fetch_and_update_data()

# 檢查資料庫是否存在或是否有資料
regions = load_regions()
if not regions:
    st.warning("⚠️ 資料庫中目前沒有資料。正在嘗試使用 API 自動抓取...")
    fetch_and_update_data()
    st.stop()

# 建立分頁
tab1, tab2 = st.tabs(["🌤 一週天氣預報", "🍚 水稻生長統計"])

# --- 分頁 1: 天氣預報 ---
with tab1:
    col1, col2 = st.columns([1, 3])
    with col1:
        selected_region = st.selectbox("請選擇地區", regions)
    
    if selected_region:
        df_forecast = load_forecast(selected_region)
        
        # 顯示關鍵指標 (以第一筆資料/明天為準)
        if not df_forecast.empty:
            next_day = df_forecast.iloc[0]
            st.subheader(f"📍 {selected_region} - 預報概況 ({next_day['date']})")
            
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("日期", next_day['date'])
            m2.metric("天氣現象", next_day['weather_desc'])
            m3.metric("氣溫範圍", f"{next_day['min_temp']}°C - {next_day['max_temp']}°C")
            m4.metric("度日 (GDD)", next_day['degree_day'], help="植物發育所需之有效溫度單位")

            st.divider()
            
            # 圖表區
            col_chart1, col_chart2 = st.columns(2)

            with col_chart1:
                st.markdown("### 🌡️ 氣溫走勢圖")
                fig_temp = px.line(df_forecast, x='date', y=['max_temp', 'min_temp'], 
                                   markers=True, 
                                   labels={'value': '溫度 (˚C)', 'date': '日期', 'variable': '指標'},
                                   title=f"{selected_region} 未來一週氣溫")
                new_names = {'max_temp': '最高溫', 'min_temp': '最低溫'}
                fig_temp.for_each_trace(lambda t: t.update(name = new_names[t.name],
                                                           legendgroup = new_names[t.name],
                                                           hovertemplate = t.hovertemplate.replace(t.name, new_names[t.name])
                                                          ))
                st.plotly_chart(fig_temp, use_container_width=True)

            with col_chart2:
                st.markdown("### 🌱 農業度日 (GDD)")
                fig_gdd = px.bar(df_forecast, x='date', y='degree_day', 
                                 text='degree_day', color='degree_day',
                                 labels={'degree_day': '度日', 'date': '日期'},
                                 title="每日植物生長度日")
                fig_gdd.update_traces(textposition='outside')
                st.plotly_chart(fig_gdd, use_container_width=True)

            with st.expander("查看詳細數據表格"):
                st.dataframe(df_forecast)

# --- 分頁 2: 水稻統計 ---
with tab2:
    st.header("🍚 水稻作物生長監測 (臺農67號)")
    df_rice = load_rice_stats()
    
    if df_rice.empty:
        st.info("目前沒有水稻統計資料。")
    else:
        rice_regions = df_rice['region'].unique()
        selected_rice_region = st.selectbox("選擇監測地區", rice_regions, key='rice_region')
        
        region_data = df_rice[df_rice['region'] == selected_rice_region]
        
        st.subheader(f"📊 {selected_rice_region} - 生長狀況分析")
        
        col_a, col_b = st.columns(2)
        
        with col_a:
            st.markdown("#### 📅 15年歷史平均值")
            hist_data = region_data[region_data['stat_type'] == '15_year_avg']
            display_hist = hist_data[['stage_desc', 'growing_days', 'accumulated_temp']].copy()
            display_hist.columns = ['生長階段', '平均生育日數(天)', '平均累積積溫']
            st.dataframe(display_hist, hide_index=True)
            
        with col_b:
            st.markdown("#### 🌾 本年度 (Current Season)")
            curr_data = region_data[region_data['stat_type'] == 'this_year']
            
            if not curr_data.empty:
                row = curr_data.iloc[0]
                st.info(f"**統計區間:** {row['start_date']} 至 {row['end_date']}")
                c1, c2 = st.columns(2)
                c1.metric("目前生育日數", f"{row['growing_days']} 天")
                c2.metric("目前累積積溫", f"{row['accumulated_temp']}")
                st.caption(f"生長階段描述: {row['stage_desc']}")
            else:
                st.write("尚無本年度資料。")

        st.divider()
        st.markdown("### 📈 生育日數比較")
        
        chart_data = region_data[['stat_type', 'stage_desc', 'growing_days']].copy()
        chart_data['類型'] = chart_data['stat_type'].map({'15_year_avg': '15年平均', 'this_year': '本年度'})
        
        fig_comp = px.bar(chart_data, x='stage_desc', y='growing_days', color='類型', barmode='group',
                          labels={'growing_days': '天數', 'stage_desc': '生長階段'},
                          title="生育日數對比 (平均 vs 今年)")
        st.plotly_chart(fig_comp, use_container_width=True)