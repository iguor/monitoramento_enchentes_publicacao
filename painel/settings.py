"""Carrega apenas configurações conhecidas dos secrets do Streamlit Cloud."""
import json
import os
import streamlit as st


def load_secrets():
    try:
        values=st.secrets.to_dict()
    except (FileNotFoundError,st.errors.StreamlitSecretNotFoundError):
        return
    for name in ('MONITORAMENTO_AUTH','MONITORAMENTO_FONTE','MONITORAMENTO_DEVICE_ID',
                 'PROTOTIPO_USUARIO','PROTOTIPO_SENHA','FIREBASE_PROJECT_ID','FIREBASE_DATABASE_URL',
                 'FIREBASE_WEB_API_KEY','FIREBASE_STORAGE_BUCKET','IARAH_API_URL'):
        if name in values:
            os.environ[name]=str(values[name])
    account=values.get('firebase_service_account')
    if account:
        os.environ['FIREBASE_SERVICE_ACCOUNT_JSON']=json.dumps(account)
