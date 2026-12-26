from django import forms


class PrivateFileInput(forms.ClearableFileInput):
    """Upload sem o link "Atualmente: …".

    Os arquivos não são servidos por MEDIA_URL (/_media_interna/ só é acessível por rotas próprias),
    então o link padrão do Django sempre dava 404.
    """

    template_name = "core/widgets/file_input.html"
    clear_checkbox_label = "Remover arquivo"
    input_text = "Trocar por outro"
