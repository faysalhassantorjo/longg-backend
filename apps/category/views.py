from rest_framework import generics, permissions
from .models import Category, Collection
from .serializers import CategorySerializer, CollectionSerializer


class CategoryListCreateAPIView(generics.ListCreateAPIView):
    queryset = Category.objects.select_related('parent').order_by('-created_at')
    serializer_class = CategorySerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [permissions.IsAdminUser()]
        return [permissions.AllowAny()]


class CategoryDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Category.objects.select_related('parent').all()
    serializer_class = CategorySerializer

    def get_permissions(self):
        if self.request.method in ('PUT', 'PATCH', 'DELETE'):
            return [permissions.IsAdminUser()]
        return [permissions.AllowAny()]


class CollectionListCreateAPIView(generics.ListCreateAPIView):
    queryset = Collection.objects.all().order_by('-created_at')
    serializer_class = CollectionSerializer

    def get_permissions(self):
        if self.request.method == 'POST':
            return [permissions.IsAdminUser()]
        return [permissions.AllowAny()]


class CollectionDetailAPIView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Collection.objects.all()
    serializer_class = CollectionSerializer

    def get_permissions(self):
        if self.request.method in ('PUT', 'PATCH', 'DELETE'):
            return [permissions.IsAdminUser()]
        return [permissions.AllowAny()]
